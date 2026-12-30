"""Verified policy operations for cave drainage."""

from __future__ import annotations

import math

from visualtest.previews.bundle import block_bounds, integer

POLICY_VERSION = "cave-drainage-geometric-v1"


MAX_VOXELS = 4_194_304


MAX_QUEUE_BYTES = 128 * 1024 * 1024


MAX_DECODED_BYTES = 320 * 1024 * 1024


MAX_COMPRESSED_BYTES = 128 * 1024 * 1024


MAX_PATHS = 16


MAX_PATH_STEPS = 8192


UNKNOWN = 65535


NO_HEAD = -(1 << 31)


CATEGORIES = {"air", "plain-water", "waterlogged", "other-fluid", "solid", "uncertain"}


COLLISIONS = {"empty", "full", "partial", "unknown"}


COLORS = {
    "air": "#e8f0f3",
    "plain-water": "#428bd1",
    "waterlogged": "#687e9b",
    "other-fluid": "#ee8b36",
    "solid": "#766f63",
    "uncertain": "#d79bdb",
    "unobserved": "#fff",
}


def preflight(bounds, halo_chunks, min_y, max_y_exclusive):
    """Freeze worst-case volume/queue/JSON budgets before world generation."""
    bounds = block_bounds(bounds)
    halo = integer(halo_chunks, "cave halo chunks", 0, 8)
    lo = integer(min_y, "cave minimum Y", -32768, 32767)
    hi = integer(max_y_exclusive, "cave maximum Y", lo + 1, 32768)
    if hi - lo > 4096:
        raise ValueError("Cave dimension height exceeds the supported 4096-block limit")
    observed = {}
    for axis in ("X", "Z"):
        observed[f"min{axis}"] = (bounds[f"min{axis}"] // 16 - halo) * 16
        observed[f"max{axis}Exclusive"] = (
            (bounds[f"max{axis}Exclusive"] - 1) // 16 + 1 + halo
        ) * 16
    columns = (observed["maxXExclusive"] - observed["minX"]) * (
        observed["maxZExclusive"] - observed["minZ"]
    )
    voxels = columns * (hi - lo)
    queue_bytes = voxels * 32
    decoded_bytes = voxels * 64 + columns * 1024
    if (
        voxels > MAX_VOXELS
        or queue_bytes > MAX_QUEUE_BYTES
        or decoded_bytes > MAX_DECODED_BYTES
    ):
        side = max(1, int(math.sqrt(MAX_VOXELS // (hi - lo))) - 32 * halo - 32)
        suggestion = [
            bounds["minX"],
            bounds["minZ"],
            min(bounds["maxXExclusive"], bounds["minX"] + side),
            min(bounds["maxZExclusive"], bounds["minZ"] + side),
        ]
        raise ValueError(
            f"Cave volume exceeds its pre-generation budget: {voxels} voxels, {queue_bytes} queue bytes, {decoded_bytes} decoded bytes. "
            "Try a smaller rectangle --block-bounds "
            + " ".join(map(str, suggestion))
            + "; reduce --halo-chunks if the halo alone exceeds the budget."
        )
    return {
        "blockBounds": bounds,
        "observedBounds": observed,
        "haloChunks": halo,
        "minY": lo,
        "maxYExclusive": hi,
        "voxelCount": voxels,
        "columnCount": columns,
        "estimatedQueueBytes": queue_bytes,
        "estimatedDecodedBytes": decoded_bytes,
        "limits": {
            "maxVoxels": MAX_VOXELS,
            "maxQueueBytes": MAX_QUEUE_BYTES,
            "maxDecodedBytes": MAX_DECODED_BYTES,
            "maxCompressedBytes": MAX_COMPRESSED_BYTES,
        },
    }
