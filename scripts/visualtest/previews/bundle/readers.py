"""Read published single-scene and regional previews without running producers."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from visualtest.runtime.files import (
    _resolved_path,
    bundle_path,
    digest,
    entry,
    integer,
    read_json,
    verify_reference,
)

from .constants import DENSE_GENERATION, SPACINGS
from .grid import dense_generation, grid_sample_limit, regional_bounds, tile_grid
from .ownership import validate_windows
from .tiles import VerifiedTile
from .worker import verify_worker_result


def read_preview(root: Path) -> tuple[dict[str, Any], VerifiedTile]:
    """Load only a published, independently verified single-tile preview."""
    root = _resolved_path(Path(root))
    index = read_json(bundle_path(root, "preview.json"))
    entry(index, "preview")
    if (
        index.get("status") != "complete"
        or not isinstance(index.get("tiles"), list)
        or len(index["tiles"]) != 1
    ):
        raise ValueError("Preview is not a complete single-tile bundle")
    plan = read_json(verify_reference(root, index.get("plan")))
    entry(plan, "preview-plan")
    if plan["id"] != index["id"]:
        raise ValueError("Preview and plan IDs differ")
    request = read_json(verify_reference(root, plan.get("request")))
    entry(request, "preview-request")
    if request["id"] != plan["id"]:
        raise ValueError("Request and plan IDs differ")
    if verify_reference(root, index.get("workerResult")) != bundle_path(
        root, "worker-result.json"
    ):
        raise ValueError("Preview index points to a different worker receipt")
    result, tile = verify_worker_result(root, request)
    if index["tiles"] != [result["tile"]] or index.get("inputs") != result["inputs"]:
        raise ValueError("Preview index differs from verified worker receipts")
    scenario = read_json(verify_reference(root, plan.get("scenario")))
    if (
        plan["scenario"]["sha256"] != request["scenarioSha256"]
        or index.get("seed") != scenario.get("seed")
        or plan.get("seed") != scenario.get("seed")
    ):
        raise ValueError("Preview seed or scenario differs from the frozen plan")
    for key in ("blockBounds", "grid", "statistics"):
        if index.get(key) != tile.receipt[key]:
            raise ValueError(f"Preview index has inconsistent {key}")
    if (
        plan.get("blocksPerPixel") != request["blocksPerPixel"]
        or plan.get("requestedBounds") != request.get("blockBounds")
        or plan.get("codeIdentity") != request.get("codeIdentity")
        or ("layers" in request and plan.get("layers") != request["layers"])
        or plan.get("sourceProvenance") != request.get("sourceProvenance")
        or plan.get("provenanceSampling") != request.get("provenanceSampling")
        or plan.get("replayBoundsSource") != request.get("replayBoundsSource")
        or plan.get("renderOptions") != request.get("renderOptions")
        or index.get("renderOptions") != request.get("renderOptions")
        or plan.get("generationMode") != request.get("generationMode")
        or plan.get("samplePercent") != request.get("samplePercent")
        or plan.get("samplingSeed") != request.get("samplingSeed")
    ):
        raise ValueError("Preview plan differs from the frozen request")
    return index, tile


def read_regional_preview(root: Path) -> tuple[dict[str, Any], list[VerifiedTile]]:
    """Verify a published regional index, preserving absent coverage as gaps.

    Receipt and payload references inside each attempt are relative to that
    immutable attempt directory. Index references are relative to the region.
    """
    from visualtest.surveys.plan import plan_document_digest

    root = _resolved_path(Path(root))
    index_path = bundle_path(root, "preview.json")
    frozen_index = digest(index_path)
    index = read_json(index_path)
    entry(index, "preview-regional")
    if index.get("status") not in ("complete", "partial"):
        raise ValueError("Regional preview has no published coverage")
    plan = read_json(verify_reference(root, index.get("plan")))
    entry(plan, "preview-regional-plan")
    if plan["id"] != index["id"] or plan.get("planDigest") != plan_document_digest(
        plan
    ):
        raise ValueError("Regional preview plan identity differs")
    if "renderOptions" in plan and index.get("renderOptions") != plan["renderOptions"]:
        raise ValueError("Regional rendering differs from the frozen plan")
    verify_reference(root, plan.get("originalScenario"))
    resources = plan.get("resources")
    if not isinstance(resources, list) or len(resources) > 4096:
        raise ValueError("Regional plan has no bounded archived resource inventory")
    for reference in resources:
        verify_reference(root, reference)
    bounds = regional_bounds(plan.get("blockBounds"))
    global_grid = plan.get("globalGrid")
    if not isinstance(global_grid, dict) or global_grid.get("blockBounds") != bounds:
        raise ValueError("Regional plan has an inconsistent global grid")
    if dense_generation(plan) and any(
        index.get(key) != plan.get(key)
        for key in ("generationMode", "samplingPolicy", "overviewGrid")
    ):
        raise ValueError("Regional index differs from the frozen native block grids")
    spacing = integer(plan.get("blocksPerPixel"), "regional spacing", 1, 64)
    if spacing not in SPACINGS:
        raise ValueError("Unsupported regional sample spacing")
    width = (bounds["maxXExclusive"] - bounds["minX"] + spacing - 1) // spacing
    height = (bounds["maxZExclusive"] - bounds["minZ"] + spacing - 1) // spacing
    if (
        any(
            type(global_grid.get(key)) is not int or global_grid[key] != value
            for key, value in (
                ("width", width),
                ("height", height),
                ("blocksPerPixel", spacing),
            )
        )
        or width * height > grid_sample_limit(global_grid)
        or plan.get("grid") != global_grid
        or (plan.get("generationMode") == DENSE_GENERATION and spacing != 1)
    ):
        raise ValueError("Regional plan grid dimensions differ from its bounds")
    scenario_ref = plan.get("scenario")
    scenario = read_json(verify_reference(root, scenario_ref))
    if scenario.get("seed") != plan.get("seed"):
        raise ValueError("Regional plan seed differs from the scenario")
    for key in ("blockBounds", "grid", "globalGrid", "seed"):
        if index.get(key) != plan.get(key):
            raise ValueError(f"Regional preview index has inconsistent {key}")
    planned = plan.get("tiles")
    references = index.get("tiles")
    if (
        not isinstance(planned, list)
        or not 1 <= len(planned) <= 4096
        or not isinstance(references, list)
        or len(references) > len(planned)
        or any(
            not isinstance(tile, dict) or not isinstance(tile.get("id"), str)
            for tile in planned
        )
    ):
        raise ValueError("Invalid regional tile inventory")
    by_id = {tile["id"]: tile for tile in planned}
    if len(by_id) != len(planned):
        raise ValueError("Duplicate planned regional tile ID")
    # Validate owners even when their payloads have not been sampled yet.
    for tile in planned:
        window = tile.get("sampleWindow")
        if not isinstance(window, dict) or any(
            type(window.get(key)) is not int
            for key in ("minColumn", "maxColumnExclusive", "minRow", "maxRowExclusive")
        ):
            raise ValueError("Planned regional tile has no sample window")
        grid = {
            "width": window.get("maxColumnExclusive", 0) - window.get("minColumn", 0),
            "height": window.get("maxRowExclusive", 0) - window.get("minRow", 0),
            "blocksPerPixel": spacing,
            "anchorX": bounds["minX"],
            "anchorZ": bounds["minZ"],
            "sampleRule": "clamped-cell-centre-v1",
            "rowOrder": "z-south-x-east",
        }
        tile_grid(
            {
                "blockBounds": tile.get("bounds"),
                "grid": grid,
                "globalGrid": global_grid,
                "sampleWindow": window,
            }
        )
    validate_windows(global_grid, planned)
    tiles, seen, attempts = [], set(), set()
    source_versions = {}
    resource_identity = None
    for reference in references:
        if not isinstance(reference, dict):
            raise ValueError("Invalid regional receipt reference")
        identifier = reference.get("id")
        if identifier not in by_id or identifier in seen:
            raise ValueError("Unknown or duplicate completed regional tile")
        seen.add(identifier)
        planned_tile = by_id[identifier]
        request_path = verify_reference(root, reference.get("request"))
        worker_path = verify_reference(root, reference.get("workerResult"))
        attempt_root = request_path.parent
        if (
            request_path.name != "request.json"
            or worker_path != attempt_root / "worker-result.json"
            or attempt_root in attempts
        ):
            raise ValueError(
                "Regional receipt points to a different or aliased attempt"
            )
        attempts.add(attempt_root)
        request = read_json(request_path)
        if request.get("generationMode") != plan.get("generationMode"):
            raise ValueError(
                "Regional tile request differs from frozen generation mode"
            )
        if any(
            request.get(key) != plan.get(key)
            for key in ("samplePercent", "samplingSeed")
        ):
            raise ValueError(
                "Regional tile request differs from frozen block selection"
            )
        for key, expected in (
            ("globalGrid", global_grid),
            ("sampleWindow", planned_tile["sampleWindow"]),
            ("blockBounds", planned_tile["bounds"]),
            ("blocksPerPixel", spacing),
            ("scenarioSha256", plan["scenario"]["sha256"]),
            ("layers", plan.get("layers")),
            ("codeIdentity", plan.get("codeIdentity")),
            ("sourceProvenance", False),
        ):
            if request.get(key) != expected:
                raise ValueError(f"Regional tile request differs from frozen {key}")
        result, tile = verify_worker_result(attempt_root, request)
        inventory = read_json(
            verify_reference(attempt_root, result["inputs"]["inventory"])
        )
        identity = {
            key: inventory.get(key)
            for key in (
                "javaVersion",
                "javaVendor",
                "minecraftVersion",
                "packOrder",
                "surfaceBiomes",
            )
        }
        identity["resolvedPresetSha256"] = result["inputs"]["preset"]["sha256"]
        identity["resources"] = sorted(
            (value.get("resource", value["path"]), value["sha256"])
            for value in inventory["resources"]
        )
        if resource_identity is not None and resource_identity != identity:
            raise ValueError(
                "Regional tiles contain incompatible runtime or resource identities"
            )
        resource_identity = identity
        if tile.quality:
            from visualtest.previews.source_quality import is_derived_registry_cache

            for record in tile.quality["generationInventory"]["inventory"]["records"]:
                if is_derived_registry_cache(record):
                    continue
                key = tuple(
                    record.get(name)
                    for name in ("dataset", "provider", "zoom", "resource")
                )
                versions = source_versions.setdefault(key, set())
                versions.update(
                    (version["sha256"], version["bytes"])
                    for version in record["versions"]
                )
                if len(versions) > 1:
                    raise ValueError(
                        "Regional tiles contain mixed consumed source byte versions"
                    )
        tiles.append(tile)
    if index["status"] != ("complete" if len(tiles) == len(planned) else "partial"):
        raise ValueError("Regional status differs from verified tile coverage")
    if tiles and any(tile.settings != tiles[0].settings for tile in tiles):
        raise ValueError("Regional tiles contain different effective profiles")
    outcomes = index.get("tileOutcomes")
    if (
        not isinstance(outcomes, dict)
        or set(outcomes) != set(by_id)
        or any(
            value not in ("pending", "complete", "failed", "interrupted")
            for value in outcomes.values()
        )
        or {identifier for identifier, value in outcomes.items() if value == "complete"}
        != seen
    ):
        raise ValueError("Regional tile outcomes differ from verified receipts")
    coverage = index.get("coverage")
    if not isinstance(coverage, dict):
        raise ValueError("Regional preview has no machine-readable coverage")
    valid = sum(tile.receipt["statistics"]["validSamples"] for tile in tiles)
    completed = sum(tile.receipt["statistics"]["plannedSamples"] for tile in tiles)
    for key, expected in (
        ("plannedTiles", len(planned)),
        ("completeTiles", len(tiles)),
        ("failedTiles", sum(value == "failed" for value in outcomes.values())),
        (
            "interruptedTiles",
            sum(value == "interrupted" for value in outcomes.values()),
        ),
        ("plannedSamples", width * height),
        ("completedSamples", completed),
        ("validSamples", valid),
        ("missingSamples", width * height - valid),
    ):
        if type(coverage.get(key)) is not int or coverage[key] != expected:
            raise ValueError(f"Regional coverage has an incorrect {key} count")
    if coverage.get("complete") is not (len(tiles) == len(planned)):
        raise ValueError(
            "Regional coverage completion flag differs from verified receipts"
        )
    if digest(index_path) != frozen_index:
        raise ValueError("Regional preview changed while reading its receipts")
    return index, tiles
