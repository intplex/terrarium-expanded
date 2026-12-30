"""Validate worker completion against frozen requests and effective settings."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from visualtest.runtime.files import (
    bundle_path,
    entry,
    filesystem_path,
    integer,
    read_json,
    verify_reference,
)

from .constants import DENSE_GENERATION, SHA256, SPACINGS, TILED_STORAGE
from .grid import block_bounds
from .tiles import VerifiedTile, verify_tile


def _verify_effective_settings(
    settings: dict[str, Any], scenario: dict[str, Any]
) -> None:
    """Effective receipts spell out defaults; omitted values are unavailable."""
    integer(settings.get("zoom"), "effective zoom", 8, 12)
    for name, expected in (("min_y", -64), ("height", 384), ("max_terrain_y", 319)):
        if type(settings.get(name)) is not int or settings[name] != expected:
            raise ValueError(f"Unsupported or missing effective {name}")
    mountain = integer(
        settings.get("max_mountain_y"), "effective max_mountain_y", 2, 319
    )
    requested_mountain = integer(
        settings.get("requested_max_mountain_y"), "requested_max_mountain_y", 2, 2031
    )
    if mountain != min(requested_mountain, 319):
        raise ValueError("Effective mountain height does not match the dimension cap")
    floor = integer(
        settings.get("ocean_floor_y"), "effective ocean_floor_y", 0, mountain - 2
    )
    integer(settings.get("sea_level"), "effective sea_level", floor + 1, mountain - 1)
    if (
        settings.get("noise_settings") != "terrarium_expanded:earth_overworld"
        or settings.get("dimension_type") != "minecraft:overworld"
    ):
        raise ValueError("Unsupported or missing effective noise settings/dimension")
    requested_integration = settings.get("requested_biome_integration")
    if (
        requested_integration not in ("auto", "vanilla")
        or settings.get("biome_integration") != "vanilla"
    ):
        raise ValueError("Unsupported or missing effective biome integration")
    scenario_settings = scenario.get("settings")
    if requested_integration == "auto" and (
        not isinstance(scenario_settings, dict)
        or scenario_settings.get("base") != "bundled"
    ):
        raise ValueError(
            "Automatic preview integration is supported only for bundled scenarios"
        )
    modes = (
        "even_scale",
        "sea_level_detail",
        "high_elevation_detail",
        "compressed_middle_heights",
    )
    for name in ("below_sea_height_mode", "above_sea_height_mode"):
        if settings.get(name) not in modes:
            raise ValueError(f"Unsupported or missing effective {name}")
    for name in (
        "terrain_base_url",
        "biomes_base_url",
        "surface_water_base_url",
        "coastline_base_url",
    ):
        if not isinstance(settings.get(name), str) or not settings[name].strip():
            raise ValueError(f"Missing effective {name}")
    if settings.get("terrain_fixes") not in ("none", "isolated_columns"):
        raise ValueError("Unsupported or missing effective terrain_fixes")
    for name in ("world_border", "generate_structures"):
        if type(settings.get(name)) is not bool:
            raise ValueError(f"Missing effective boolean {name}")
    for name, limit in (("spawn_latitude", 85.0511287798066), ("spawn_longitude", 180)):
        value = settings.get(name)
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or not -limit <= value <= limit
        ):
            raise ValueError(f"Invalid or missing effective {name}")
    generation = settings.get("generation")
    if not isinstance(generation, dict) or any(
        type(generation.get(name)) is not bool
        for name in (
            "caves",
            "canyons",
            "extra_underground",
            "aquifers",
            "lava_aquifers",
            "villages",
        )
    ):
        raise ValueError("Effective generation settings require all six booleans")
    water = settings.get("inland_water")
    if not isinstance(water, dict) or any(
        type(water.get(name)) is not bool
        for name in ("enabled", "water_suppression", "water_infill")
    ):
        raise ValueError("Effective inland_water settings require all three booleans")
    integer(
        water.get("min_water_months"), "effective inland_water.min_water_months", 1, 12
    )


def verify_worker_result(
    root: Path,
    request: dict[str, Any],
) -> tuple[dict[str, Any], VerifiedTile]:
    entry(request, "preview-request")
    if (
        type(request.get("blocksPerPixel")) is not int
        or request["blocksPerPixel"] not in SPACINGS
        or not SHA256.fullmatch(str(request.get("scenarioSha256", "")))
        or not isinstance(request.get("codeIdentity"), dict)
    ):
        raise ValueError("Malformed frozen preview request")
    layers = request.get("layers")
    if "layers" in request and (
        not isinstance(layers, list)
        or any(not isinstance(layer, str) or not layer for layer in layers)
        or len(set(layers)) != len(layers)
    ):
        raise ValueError("Frozen preview layers must be distinct nonempty names")
    if request.get("blockBounds") is not None:
        block_bounds(request["blockBounds"])
    if "sourceProvenance" in request and type(request["sourceProvenance"]) is not bool:
        raise ValueError("sourceProvenance must be a boolean")
    if not request.get("sourceProvenance", False) and "provenanceSampling" in request:
        raise ValueError("Replay grid requires explicit source provenance")
    result = read_json(bundle_path(root, "worker-result.json"))
    entry(result, "preview-worker-result")
    if result["id"] != request["id"] or result.get("status") != "complete":
        raise ValueError(
            f"Preview worker did not complete: {result.get('error', result.get('status'))}"
        )
    tile = verify_tile(root, result.get("tile"))
    mode = request.get("generationMode")
    if mode is not None and (
        mode != DENSE_GENERATION
        or request["blocksPerPixel"] != 1
        or tile.receipt.get("generationMode") != mode
        or tile.receipt["grid"].get("storagePolicy") != TILED_STORAGE
    ):
        raise ValueError(
            "Worker native block generation differs from the frozen request"
        )
    if layers is not None and ("biomeId" in tile.planes) != ("biomes" in layers):
        raise ValueError("Worker surface biome fields differ from the frozen layers")
    if layers is not None and "biomes" in layers:
        components = result.get("components")
        if (
            not isinstance(components, dict)
            or components.get("surfaceBiomes") != "complete"
        ):
            raise ValueError("Requested surface biome component did not complete")
    if tile.receipt["grid"]["blocksPerPixel"] != request["blocksPerPixel"]:
        raise ValueError("Worker sampling differs from the frozen request")
    if (
        request.get("blockBounds") is not None
        and tile.receipt["blockBounds"] != request["blockBounds"]
    ):
        raise ValueError("Worker bounds differ from the frozen request")
    if any(
        tile.receipt.get(key) != request.get(key)
        for key in ("globalGrid", "sampleWindow")
    ):
        raise ValueError("Worker global sampling differs from the frozen request")
    inputs = result.get("inputs")
    if (
        not isinstance(inputs, dict)
        or not {"scenario", "preset", "effectiveSettings", "inventory"} <= inputs.keys()
    ):
        raise ValueError("Worker did not retain required input identities")
    for reference in inputs.values():
        verify_reference(root, reference)
    if inputs["scenario"]["sha256"] != request["scenarioSha256"]:
        raise ValueError("Worker scenario differs from the frozen request")
    effective = read_json(verify_reference(root, inputs["effectiveSettings"]))
    entry(effective, "preview-effective-settings")
    if effective["id"] != request["id"]:
        raise ValueError("Effective settings belong to another preview")
    scenario = read_json(verify_reference(root, inputs["scenario"]))
    if not isinstance(effective.get("settings"), dict) or effective["settings"].get(
        "seed"
    ) != scenario.get("seed"):
        raise ValueError("Effective seed differs from the original scenario")
    _verify_effective_settings(effective["settings"], scenario)
    if "inventory" in inputs:
        inventory = read_json(verify_reference(root, inputs["inventory"]))
        entry(inventory, "preview-input-inventory")
        if inventory["id"] != request["id"] or inventory.get(
            "codeIdentity"
        ) != request.get("codeIdentity"):
            raise ValueError("Worker inventory differs from the frozen request")
        if layers is not None and "biomes" in layers:
            identity = inventory.get("surfaceBiomes")
            if not isinstance(identity, dict) or any(
                not isinstance(identity.get(key), str)
                or not SHA256.fullmatch(identity[key])
                for key in ("registrySha256", "resolvedMappingsSha256")
            ):
                raise ValueError("Missing surface biome registry and mapping identity")
        for key in ("resources", "retainedRuntimeInputs"):
            if not isinstance(inventory.get(key), list):
                raise ValueError(f"Missing worker input inventory: {key}")
            for reference in inventory[key]:
                path = verify_reference(root, reference)
                if "bytes" in reference and (
                    type(reference["bytes"]) is not int
                    or reference["bytes"] != filesystem_path(path).stat().st_size
                ):
                    raise ValueError("Input inventory retained length mismatch")
    from visualtest.previews.source_quality import verify_quality

    quality = verify_quality(root, tile, request)
    if (
        quality is not None
        and inventory.get("sourceQuality") != tile.receipt["sourceQuality"]
    ):
        raise ValueError("Input inventory and tile point to different source evidence")
    if quality is not None and request.get("sourceProvenance", False):
        if (
            result.get("components", {}).get("sourceProvenance")
            != quality["provenance"]["status"]
        ):
            raise ValueError("Replay component differs from recorded outcomes")
    if (
        result.get("statistics") is not None
        and result["statistics"] != tile.receipt["statistics"]
    ):
        raise ValueError("Worker and tile statistics differ")
    wall = result.get("wallTimeSeconds")
    if (
        isinstance(wall, bool)
        or not isinstance(wall, (int, float))
        or not math.isfinite(wall)
        or wall < 0
    ):
        raise ValueError("Worker wall time must be a finite nonnegative number")
    return result, VerifiedTile(
        tile.receipt, tile.planes, effective["settings"], quality
    )
