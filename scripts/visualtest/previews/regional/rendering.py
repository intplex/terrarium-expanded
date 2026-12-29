"""Derived regional maps and replacement of exclusively owned overview assets."""

from __future__ import annotations

import copy
import json
import re
import shutil
import time
import uuid
from pathlib import Path

from visualtest.maps.map_presentation import observed_window, render_options
from visualtest.maps.map_viewer import write_viewer
from visualtest.maps.preview_layers import select_layers
from visualtest.previews.bundle import digest, filesystem_path, read_json
from visualtest.previews.bundle.constants import DENSE_GENERATION
from visualtest.previews.controller import _layer_records
from visualtest.runtime.publication import atomic_json
from visualtest.runtime.timing import Timings

from .publication import _publish, _report


def _render(
    output,
    plan,
    records,
    verified,
    outcomes,
    metrics,
    previous_layers=None,
    *,
    state=None,
    timing=None,
):
    timing = timing or Timings()
    started = time.monotonic()
    layers, viewer = {}, None
    if verified and plan["layers"] and plan.get("generationMode") == DENSE_GENERATION:
        from visualtest.maps.tiled.publisher import publish_tiled_region

        with timing.phase("mapRendering"):
            result = publish_tiled_region(
                output, plan, records, timing=timing, tiles=verified
            )
        layers, viewer = result["layers"], result["viewer"]
        if metrics is not None:
            metrics["derivedAssets"] = result["assetStatistics"]
    elif verified and plan["layers"]:
        from visualtest.maps.preview_layers import render_regional_layers

        root = output / "renders" / ("render-" + uuid.uuid4().hex)
        filesystem_path(root).mkdir(parents=True, exist_ok=False)
        atomic_json(
            root / "owner.json",
            {"schemaVersion": 1, "kind": "preview-derived-owner", "id": plan["id"]},
        )
        rendered = {}
        with timing.phase("mapRendering"):
            for name in plan["layers"]:
                with timing.phase("map." + name):
                    rendered.update(
                        render_regional_layers(
                            list(verified.values()),
                            root / "images",
                            (name,),
                            plan["blockBounds"],
                            map_details=plan.get("renderOptions", {}).get(
                                "mapDetails", "all"
                            ),
                            uncertainty_overlay=plan.get("renderOptions", {}).get(
                                "uncertaintyOverlay", True
                            ),
                        )
                    )
        layers = _layer_records(rendered, output)
        with timing.phase("viewer"):
            viewer = write_viewer(
                output,
                plan["id"],
                list(verified.values()),
                layers,
                bounds=plan["blockBounds"],
                grid=plan["grid"],
                window=observed_window(list(verified.values())),
                evidence_root=output,
                asset_directory=(root.relative_to(output) / "viewer").as_posix(),
            )
    if metrics is not None:
        metrics["renderingWallTimeSeconds"] = time.monotonic() - started
        metrics["controllerWallTimeSeconds"] = timing.snapshot()["elapsedSeconds"]
    with timing.phase("publication"):
        index = _publish(
            output,
            plan,
            records,
            verified,
            outcomes,
            layers=layers,
            metrics=metrics,
            viewer=viewer,
            state=state,
            timings=timing.snapshot(),
        )
    if plan.get("derivedOverviewRetention") == "current-only-v1":
        with timing.phase("overviewCleanup"):
            roots = {
                Path(value["image"]).parent.parent
                for value in (previous_layers or {}).values()
            }
            for relative in roots:
                if (
                    len(relative.parts) != 2
                    or relative.parts[0] != "renders"
                    or not re.fullmatch(r"render-[0-9a-f]{32}", relative.parts[1])
                ):
                    continue
                target = output / relative
                if (
                    target.is_symlink()
                    or (output / "renders").is_symlink()
                    or not target.exists()
                ):
                    continue
                if target.resolve() != target or not target.resolve().is_relative_to(
                    output / "renders"
                ):
                    raise ValueError("Previous overview directory was redirected")
                marker = target / "owner.json"
                if marker.is_file() and read_json(marker) == {
                    "schemaVersion": 1,
                    "kind": "preview-derived-owner",
                    "id": plan["id"],
                }:
                    shutil.rmtree(target)
    return index


def execute_regional_render(
    source, output, layers, *, map_details="all", uncertainty_overlay=True
):
    from visualtest.maps.preview_layers import render_regional_layers
    from visualtest.previews.bundle import read_regional_preview

    source, output = Path(source).resolve(strict=True), Path(output).resolve()
    if output.exists():
        raise FileExistsError(f"Render output must be a new directory: {output}")
    names = select_layers(layers)
    render_options(map_details, uncertainty_overlay)
    if not names:
        raise ValueError("Render requires at least one layer")
    parent_digest = digest(source / "preview.json")
    index, tiles = read_regional_preview(source)
    filesystem_path(output).mkdir(parents=True, exist_ok=False)
    started = time.monotonic()
    if index.get("generationMode") == DENSE_GENERATION:
        from visualtest.maps.tiled.publisher import publish_tiled_region

        plan = read_json(source / "plan.json")
        plan["layers"] = list(names)
        plan["renderOptions"] = {
            "mapDetails": map_details,
            "uncertaintyOverlay": uncertainty_overlay,
        }
        result = publish_tiled_region(
            output,
            plan,
            index["tiles"],
            tiles={record["id"]: tile for record, tile in zip(index["tiles"], tiles)},
            evidence_root=source,
        )
        rendered, viewer = result["layers"], result["viewer"]
    else:
        rendered = _layer_records(
            render_regional_layers(
                tiles,
                output / "images",
                names,
                index["blockBounds"],
                map_details=map_details,
                uncertainty_overlay=uncertainty_overlay,
            ),
            output,
        )
        viewer = write_viewer(
            output,
            "viewer-" + index["id"],
            tiles,
            rendered,
            bounds=index["blockBounds"],
            grid=index["grid"],
            coverage=index["coverage"],
            window=observed_window(tiles),
            evidence_root=source,
        )
    if index.get("generationMode") != DENSE_GENERATION:
        read_regional_preview(source)
    if digest(source / "preview.json") != parent_digest:
        raise ValueError("Parent regional preview changed during rendering")
    result = copy.deepcopy(index)
    result.update(
        kind="preview-render",
        id="render-" + uuid.uuid4().hex,
        status="complete",
        layers=rendered,
        viewer=viewer,
        parent={"id": index["id"], "path": str(source), "indexSha256": parent_digest},
        wallTimeSeconds=time.monotonic() - started,
        worldCreated=False,
        renderOptions={
            "mapDetails": map_details,
            "uncertaintyOverlay": uncertainty_overlay,
        },
        observedSampleWindow=observed_window(tiles),
    )
    result["components"]["rendering"] = "complete"
    # Producer references are relative to the parent bundle, while this derived
    # record is rooted at its own output. Pin that graph through parent instead.
    result.pop("plan", None)
    result.pop("tiles", None)
    atomic_json(output / "render.json", result)
    _report(output, result)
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
