"""Capture limits, observation semantics and bounded preflight."""

from __future__ import annotations

from typing import Any

from visualtest.previews.bundle import (
    block_bounds,
    integer,
)

POLICY_VERSION = "water-placement-v1"


PHASE = "server-post-tick-after-full-v1"


REFERENCE_POLICY = "production-source-reference-v11"


MAX_COLUMNS = 16_384


MAX_VOXELS = 1_048_576


MAX_COMPRESSED_BYTES = 64 * 1024 * 1024


MAX_DECODED_BYTES = 256 * 1024 * 1024


MAX_ESTIMATED_RETAINED_BYTES = 512 * 1024 * 1024


MODEL_FIELDS = (
    "terrainY",
    "effectiveSolidTopY",
    "oceanMask",
    "inlandWaterInterior",
    "waterBodyKind",
    "inlandWaterY",
    "mappedWaterSurfaceY",
    "waterDataComplete",
)


COLORS = {
    "unobserved": (130, 83, 156, 255),
    "unknown-model-support": (195, 145, 207, 255),
    "no-candidate": (215, 211, 201, 255),
    "open-water": (40, 125, 218, 255),
    "flowing-water": (51, 188, 208, 255),
    "missing-water": (219, 103, 62, 255),
    "ice-covered": (193, 231, 245, 255),
    "waterlogged": (78, 159, 112, 255),
    "embedded-water": (39, 105, 111, 255),
    "other-fluid": (233, 161, 48, 255),
}


INTERPRETATION = (
    "One snapshot measures observed block agreement with a later full-resolution model reference. "
    "It cannot establish cause, original placement time, transient history or equilibrium. "
    "Water below the band is descriptive: submerged shafts, isolated bed infill and cave water "
    "are not defects solely because they extend below that band. Original preview samples "
    "are joined only at their exact retained coordinates."
)


def preflight(bounds, min_y, max_y_exclusive) -> dict[str, Any]:
    bounds = block_bounds(bounds)
    lo = integer(min_y, "water minimum Y", -32768, 32767)
    hi = integer(max_y_exclusive, "water maximum Y", lo + 1, 32768)
    columns = (bounds["maxXExclusive"] - bounds["minX"]) * (
        bounds["maxZExclusive"] - bounds["minZ"]
    )
    voxels = columns * (hi - lo)
    memory = voxels * 192 + columns * 2048
    if (
        hi - lo > 4096
        or columns > MAX_COLUMNS
        or voxels > MAX_VOXELS
        or memory > MAX_ESTIMATED_RETAINED_BYTES
    ):
        raise ValueError(
            "Water placement scan exceeds column/voxel/memory budget; choose smaller --block-bounds"
        )
    return dict(
        blockBounds=bounds,
        minY=lo,
        maxYExclusive=hi,
        columnCount=columns,
        voxelCount=voxels,
        estimatedRetainedBytes=memory,
        snapshotCount=1,
        limits=dict(
            maxColumns=MAX_COLUMNS,
            maxVoxels=MAX_VOXELS,
            maxCompressedBytes=MAX_COMPRESSED_BYTES,
            maxDecodedBytes=MAX_DECODED_BYTES,
            maxEstimatedRetainedBytes=MAX_ESTIMATED_RETAINED_BYTES,
        ),
    )
