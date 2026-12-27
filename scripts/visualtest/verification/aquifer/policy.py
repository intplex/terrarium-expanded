"""Verified policy operations for aquifer behavior."""

from __future__ import annotations

from typing import Any

from visualtest.previews.bundle import block_bounds, integer

POLICY_VERSION = "aquifer-fluid-intervals-v1"


PHASE = "server-post-tick-after-full-v1"


MAX_VOXELS = 4_194_304


MAX_COLUMNS = 16_384


MAX_COMPRESSED_BYTES = 64 * 1024 * 1024


MAX_DECODED_BYTES = 256 * 1024 * 1024


PRESET_PATH = "data/terrarium_expanded/worldgen/world_preset/earth.json"


PATCH_PATH = (
    "/dimensions/minecraft:overworld/generator/biome_source/generation/aquifers"
)


METRICS = (
    "dry",
    "wet",
    "water",
    "lava",
    "otherFluid",
    "waterlogged",
    "flowing",
    "source",
    "waterSource",
    "waterFlowing",
    "lavaSource",
    "lavaFlowing",
)


RELATIONS = ("below", "at", "above")


DRY = {
    "fluidId": None,
    "blockId": None,
    "source": False,
    "amount": 0,
    "waterlogged": False,
}


def preflight(bounds, min_y, max_y_exclusive) -> dict[str, Any]:
    bounds = block_bounds(bounds)
    lo = integer(min_y, "aquifer minimum Y", -32768, 32767)
    hi = integer(max_y_exclusive, "aquifer maximum Y", lo + 1, 32768)
    columns = (bounds["maxXExclusive"] - bounds["minX"]) * (
        bounds["maxZExclusive"] - bounds["minZ"]
    )
    voxels = columns * (hi - lo)
    if hi - lo > 4096 or columns > MAX_COLUMNS or voxels > MAX_VOXELS:
        raise ValueError(
            f"Aquifer observation exceeds its pre-generation budget: {columns} columns, {voxels} voxels; "
            "choose smaller --block-bounds (at most 16384 columns and 4194304 scored voxels)."
        )
    return dict(
        blockBounds=bounds,
        minY=lo,
        maxYExclusive=hi,
        columnCount=columns,
        voxelCount=voxels,
        limits=dict(
            maxVoxels=MAX_VOXELS,
            maxColumns=MAX_COLUMNS,
            maxCompressedBytes=MAX_COMPRESSED_BYTES,
            maxDecodedBytes=MAX_DECODED_BYTES,
        ),
    )
