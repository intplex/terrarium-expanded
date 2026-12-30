"""Verified policy operations for vegetation."""

from __future__ import annotations

from typing import Any

from visualtest.previews.bundle import block_bounds, integer

POLICY_VERSION = "vegetation-v1"


PHASE = "server-post-tick-after-full-v1"


CATEGORIES = ("leaves", "woody", "flowers", "saplings", "aquatic-plants", "land-plants")


MAX_COLUMNS = 16_384


MAX_VOXELS = 4_194_304


MAX_COMPRESSED_BYTES = 64 * 1024 * 1024


MAX_DECODED_BYTES = 256 * 1024 * 1024


MAX_RESULT_BYTES = 32 * 1024 * 1024


COLORS = {
    "leaves": (38, 114, 45, 255),
    "woody": (132, 87, 49, 255),
    "flowers": (235, 92, 166, 255),
    "saplings": (144, 188, 70, 255),
    "aquatic-plants": (36, 161, 178, 255),
    "land-plants": (190, 179, 53, 255),
    "bare": (229, 217, 188, 255),
    "unknown": (153, 100, 170, 255),
}


CANOPY_STOPS = (
    (1, (232, 246, 196)),
    (8, (147, 204, 121)),
    (16, (61, 153, 93)),
    (32, (24, 105, 102)),
    (64, (28, 65, 116)),
    (128, (46, 33, 89)),
    (4096, (17, 13, 36)),
)


def preflight(bounds, min_y, max_y_exclusive) -> dict[str, Any]:
    bounds = block_bounds(bounds)
    lo = integer(min_y, "vegetation minimum Y", -32768, 32767)
    hi = integer(max_y_exclusive, "vegetation maximum Y", lo + 1, 32768)
    count = (bounds["maxXExclusive"] - bounds["minX"]) * (
        bounds["maxZExclusive"] - bounds["minZ"]
    )
    voxels = count * (hi - lo)
    if (
        hi - lo > 4096
        or count > MAX_COLUMNS
        or voxels > MAX_VOXELS
        or any(
            bounds["max" + axis + "Exclusive"] - bounds["min" + axis] > 512
            for axis in ("X", "Z")
        )
    ):
        raise ValueError(
            "Vegetation scan exceeds its pre-generation column/voxel budget; select smaller --block-bounds"
        )
    return dict(
        blockBounds=bounds,
        minY=lo,
        maxYExclusive=hi,
        columnCount=count,
        voxelCount=voxels,
        limits=dict(
            maxColumns=MAX_COLUMNS,
            maxVoxels=MAX_VOXELS,
            maxCompressedBytes=MAX_COMPRESSED_BYTES,
            maxDecodedBytes=MAX_DECODED_BYTES,
        ),
    )
