"""Freeze regional sampling grids, resource inputs and bounded tile ownership."""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from bisect import bisect_left
from pathlib import Path

from visualtest.maps.map_presentation import render_options
from visualtest.maps.preview_layers import select_layers
from visualtest.previews.bundle import (
    BOUND_KEYS,
    SPACINGS,
    entry,
    filesystem_path,
    integer,
    read_json,
    verify_reference,
)
from visualtest.previews.bundle.constants import DENSE_GENERATION
from visualtest.previews.bundle.grid import dense_generation
from visualtest.previews.options import (
    DEFAULT_SOURCE_CACHE_MB,
    MAX_WORKERS,
    execution_options,
    stored_workers,
)
from visualtest.previews.sampling import (
    RANDOM_BLOCK_SAMPLING,
    expected_chunk_visits,
    selection_options,
)
from visualtest.previews.sampling import sample_percent as validate_percent
from visualtest.runtime.publication import atomic_json
from visualtest.surveys.plan import (
    MAX_PLANNED_TILES,
    _aligned_bounds,
    _template,
    plan_document_digest,
)

from . import identity as checkout_identity
from .layout import BLOCK_SAMPLING, dense_grid, dense_tiles, overview_grid
from .publication import _publish

MAX_PIXELS = 16_777_216


SAMPLING = "clamped-cell-centre-v1"


def _encoded(value):
    return (json.dumps(value, indent=2, allow_nan=False) + "\n").encode("utf-8")


def _preset_path(document, scenario, project):
    settings = document.get("settings", {})
    resource = "data/terrarium_expanded/worldgen/world_preset/earth.json"
    if "presetFile" in settings:
        return (scenario.parent / settings["presetFile"]).resolve(strict=True)
    base = settings.get("base")
    if base not in ("server-earth", "bundled"):
        raise ValueError(
            "Preview requires bundled, server-earth or presetFile settings"
        )
    return (
        project
        / (
            "common/src/main/resources"
            if base == "bundled"
            else "datapacks/server-earth"
        )
        / resource
    )


def _coordinates(bounds, axis, spacing):
    start, stop = bounds["min" + axis], bounds["max" + axis + "Exclusive"]
    return [
        min(stop - 1, value + spacing // 2) for value in range(start, stop, spacing)
    ]


def _tiles(bounds, aligned, spacing, tile_blocks):
    xs, zs = (_coordinates(bounds, axis, spacing) for axis in ("X", "Z"))
    tiles = []
    for iz, z0 in enumerate(
        range(aligned["minZ"], aligned["maxZExclusive"], tile_blocks)
    ):
        z1, lo_z = (
            min(z0 + tile_blocks, bounds["maxZExclusive"]),
            max(z0, bounds["minZ"]),
        )
        v0, v1 = bisect_left(zs, lo_z), bisect_left(zs, z1)
        if v0 == v1:
            continue
        for ix, x0 in enumerate(
            range(aligned["minX"], aligned["maxXExclusive"], tile_blocks)
        ):
            x1, lo_x = (
                min(x0 + tile_blocks, bounds["maxXExclusive"]),
                max(x0, bounds["minX"]),
            )
            u0, u1 = bisect_left(xs, lo_x), bisect_left(xs, x1)
            if u0 == u1:
                continue
            tiles.append(
                {
                    "id": f"tile-x{ix:04d}-z{iz:04d}",
                    "gridX": ix,
                    "gridZ": iz,
                    "bounds": dict(zip(BOUND_KEYS, (lo_x, lo_z, x1, z1))),
                    "sampleWindow": {
                        "minColumn": u0,
                        "maxColumnExclusive": u1,
                        "minRow": v0,
                        "maxRowExclusive": v1,
                    },
                    "retainedSamples": (u1 - u0) * (v1 - v0),
                    "touchedSnapshots": len({x // 16 for x in xs[u0:u1]})
                    * len({z // 16 for z in zs[v0:v1]}),
                }
            )
            if len(tiles) > MAX_PLANNED_TILES:
                raise ValueError(
                    "Preview exceeds 4,096 nonempty tiles; split the region or increase spacing/tile size"
                )
    return tiles


def plan_regional_preview(
    output,
    *,
    scenario,
    project,
    bounds=None,
    block_bounds=None,
    preset=None,
    zoom=None,
    spacing=1,
    tile_blocks=512,
    layers=None,
    workers=1,
    source_cache_mb=DEFAULT_SOURCE_CACHE_MB,
    keep_source_cache=False,
    source_provenance=False,
    map_details="none",
    uncertainty_overlay=True,
    sample_percent: float = 100,
):
    """Freeze an offline plan; no Java process or geographic I/O is involved."""
    output, scenario, project = map(
        lambda p: Path(p).resolve(), (output, scenario, project)
    )
    if output.exists():
        raise FileExistsError(f"Preview output must be a new directory: {output}")
    if spacing not in SPACINGS or type(spacing) is not int:
        raise ValueError("Preview spacing must be one of 1,2,4,8,16,32,64")
    integer(workers, "workers", 1, MAX_WORKERS)
    validate_percent(sample_percent)
    execution = execution_options(workers, source_cache_mb, keep_source_cache)
    integer(tile_blocks, "tile_blocks", 16, 512)
    if tile_blocks % 16:
        raise ValueError("tile_blocks must be a multiple of 16")
    if source_provenance:
        raise ValueError(
            "Regional source provenance replay is unsupported; use a bounded single-scene preview"
        )
    names = select_layers(layers)
    render_options(map_details, uncertainty_overlay)
    if sum(value is not None for value in (bounds, block_bounds, preset)) > 1:
        raise ValueError(
            "Choose exactly one area selector: bounds, block_bounds or preset"
        )
    if preset is not None:
        if preset != "canadian-arctic":
            raise ValueError("Unknown regional area preset")
        bounds = [-141, 65, -60, 84]
    original = filesystem_path(scenario).read_bytes()
    document = read_json(scenario)
    if filesystem_path(scenario).read_bytes() != original:
        raise ValueError("Scenario changed during planning")
    if document.get("settings", {}).get("base") == "server-earth":
        document, _, _, _, _ = _template(scenario)
    if (
        document.get("additionalDatapacks") != []
        or "expectedStartupFailure" in document
    ):
        raise ValueError(
            "Preview does not support extra datapacks or expected startup failures"
        )
    seed = document.get("seed")
    if (
        not isinstance(seed, str)
        or not re.fullmatch(r"-?\d+", seed)
        or not -(1 << 63) <= int(seed) < (1 << 63)
    ):
        raise ValueError("Scenario seed must be a signed decimal 64-bit integer string")
    preset_path = _preset_path(document, scenario, project)
    preset_bytes = filesystem_path(preset_path).read_bytes()
    profile = read_json(preset_path)["dimensions"]["minecraft:overworld"]["generator"][
        "biome_source"
    ]
    inherited_zoom = (
        document["settings"]
        .get("presetOverrides", {})
        .get("zoom", profile.get("zoom", 8))
    )
    overrides = []
    if zoom is not None:
        integer(zoom, "zoom", 8, 12)
        if document["settings"].get("base") != "server-earth":
            raise ValueError("Zoom edits require an editable server-earth template")
        document["settings"].setdefault("presetOverrides", {})["zoom"] = zoom
        overrides.append(
            {"field": "zoom", "inherited": inherited_zoom, "effective": zoom}
        )
    else:
        zoom = inherited_zoom
    integer(zoom, "zoom", 8, 12)
    if bounds is None and block_bounds is None:
        from visualtest.previews.source_quality import scenario_bounds

        block_bounds = scenario_bounds(document, scenario, project)
    requested, aligned = _aligned_bounds(bounds, block_bounds, zoom)
    grid = dense_grid(requested)
    overview = overview_grid(requested, spacing)
    samples = grid["width"] * grid["height"]
    tiles = dense_tiles(requested, aligned, tile_blocks)
    identity = checkout_identity.code_identity(project, output)
    identifier = "regional-" + uuid.uuid4().hex
    if "presetFile" in document["settings"]:
        document["settings"]["presetFile"] = str(output / "inputs/preset.json")
    effective_bytes = _encoded(document)
    plan = {
        "schemaVersion": 1,
        "kind": "preview-regional-plan",
        "id": identifier,
        "seed": seed,
        "zoom": zoom,
        "blocksPerPixel": 1,
        "generationMode": DENSE_GENERATION,
        **selection_options(sample_percent, seed),
        "overviewGrid": overview,
        "overviewMinimumSpacing": spacing,
        "tileBlocks": tile_blocks,
        "geographicBounds": bounds,
        "areaPreset": preset,
        "requestedBlockBounds": requested,
        "blockBounds": requested,
        "alignedBlockBounds": aligned,
        "globalGrid": grid,
        "grid": grid,
        "layers": list(names),
        **execution,
        "sourceProvenance": False,
        "samplingPolicy": BLOCK_SAMPLING
        if sample_percent == 100
        else RANDOM_BLOCK_SAMPLING,
        "derivedOverviewRetention": "current-only-v1",
        "renderOptions": {
            "mapDetails": map_details,
            "uncertaintyOverlay": uncertainty_overlay,
        },
        "codeIdentity": identity,
        "overrides": overrides,
        "scenario": {
            "path": "inputs/scenario.json",
            "sha256": hashlib.sha256(effective_bytes).hexdigest(),
        },
        "originalScenario": {
            "path": "inputs/original-scenario.json",
            "sha256": hashlib.sha256(original).hexdigest(),
        },
        "resources": [
            {
                "path": "inputs/preset.json",
                "sha256": hashlib.sha256(preset_bytes).hexdigest(),
            }
        ],
        "tiles": tiles,
        "cost": {
            "projectedColumns": (requested["maxXExclusive"] - requested["minX"])
            * (requested["maxZExclusive"] - requested["minZ"]),
            "retainedSamples": samples,
            "tileCount": len(tiles),
            "touchedSnapshots": sum(tile["touchedSnapshots"] for tile in tiles),
            "expectedSelectedColumns": samples * sample_percent / 100,
            "expectedSelectedSnapshots": expected_chunk_visits(
                requested, sample_percent
            ),
            "estimatedWorkerHeapBytes": 1024**3,
            "overviewPixels": overview["width"] * overview["height"],
            "estimatedOverviewMemoryBytes": overview["width"] * overview["height"] * 32,
            "estimatedTileRenderMemoryBytes": tile_blocks * tile_blocks * 600,
            "estimatedDecodedPlaneBytes": samples * (56 if "biomes" in names else 48),
            "estimatedEncodedBytesUpperBound": samples
            * (56 if "biomes" in names else 48)
            + len(tiles) * 32 * 65536,
            "assumptions": [
                "The native grid contains every block column. Chunk counts are upper bounds and exclude production neighbourhood reads.",
                "At sample-percent below 100, selected columns are a reproducible coordinate-hash sample; generated chunks still compute all 256 columns.",
                "Worker heap limit is 1 GiB; only bounded native tiles and shared geographic caches are resident.",
                "Overview pixel spacing controls static presentation only; native terrain, water and coordinate data retain every block.",
                "Python renders tiles with a bounded neighbour halo; native raster memory does not grow with continental area.",
                "Encoded estimate allows incompressible planes and gzip framing; excludes source cache, logs and derived maps.",
                "Startup, steady work and source I/O require a measured pilot; pixel counts do not predict elapsed time.",
            ],
        },
    }
    plan["planDigest"] = plan_document_digest(plan)
    filesystem_path(output / "inputs").mkdir(parents=True, exist_ok=False)
    filesystem_path(output / "inputs/scenario.json").write_bytes(effective_bytes)
    filesystem_path(output / "inputs/original-scenario.json").write_bytes(original)
    filesystem_path(output / "inputs/preset.json").write_bytes(preset_bytes)
    atomic_json(output / "plan.json", plan)
    _publish(output, plan, [], {}, {})
    return plan


def load_regional_plan(output):
    output = Path(output).resolve(strict=True)
    plan = read_json(output / "plan.json", max_bytes=16 * 1024 * 1024)
    entry(plan, "preview-regional-plan")
    if plan.get("planDigest") != plan_document_digest(plan):
        raise ValueError("Regional plan digest changed; create a new plan")
    for reference in [plan["scenario"], plan["originalScenario"], *plan["resources"]]:
        verify_reference(output, reference)
    execution_options(
        stored_workers(plan),
        plan.get("sourceCacheMb", DEFAULT_SOURCE_CACHE_MB),
        plan.get("keepSourceCache", False),
    )
    requested, aligned = _aligned_bounds(None, plan["blockBounds"], plan["zoom"])
    if (
        requested != plan["requestedBlockBounds"]
        or aligned != plan["alignedBlockBounds"]
    ):
        raise ValueError("Regional bounds differ from the frozen projection")
    dense = dense_generation(plan)
    if dense:
        selection_options(
            plan.get("samplePercent", 100), plan.get("samplingSeed", plan["seed"])
        )
    expected_tiles = (
        dense_tiles(requested, aligned, plan["tileBlocks"])
        if dense
        else _tiles(requested, aligned, plan["blocksPerPixel"], plan["tileBlocks"])
    )
    if expected_tiles != plan["tiles"]:
        raise ValueError("Regional sample ownership differs from the frozen grid")
    policy = (
        (
            BLOCK_SAMPLING
            if plan.get("samplePercent", 100) == 100
            else RANDOM_BLOCK_SAMPLING
        )
        if dense
        else SAMPLING
    )
    if plan.get("samplingPolicy") != policy:
        raise ValueError("Unsupported regional sampling semantics")
    if dense and (
        plan["blocksPerPixel"] != 1
        or plan["grid"] != dense_grid(requested)
        or plan["globalGrid"] != plan["grid"]
        or plan.get("overviewGrid")
        != overview_grid(requested, plan.get("overviewMinimumSpacing", 1))
        or plan["cost"]["retainedSamples"]
        != plan["grid"]["width"] * plan["grid"]["height"]
    ):
        raise ValueError("Dense regional grids differ from their frozen native columns")
    options = plan.get(
        "renderOptions", {"mapDetails": "all", "uncertaintyOverlay": True}
    )
    if not isinstance(options, dict) or set(options) != {
        "mapDetails",
        "uncertaintyOverlay",
    }:
        raise ValueError("Unsupported frozen render options")
    render_options(options["mapDetails"], options["uncertaintyOverlay"])
    return plan
