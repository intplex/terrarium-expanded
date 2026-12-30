"""Capture limits, observation semantics and bounded preflight."""

from __future__ import annotations

from typing import Any

from visualtest.previews.bundle import (
    block_bounds,
    integer,
)

POLICY_VERSION = "fluid-updates-v1"


PHASE = "server-post-tick-after-full-v1"


MAX_TICKS = 1200


MAX_COLUMNS = 16_384


MAX_VOXELS = 1_048_576


MAX_COMPRESSED_BYTES = 64 * 1024 * 1024


MAX_DECODED_BYTES = 256 * 1024 * 1024


MAX_ESTIMATED_RETAINED_BYTES = 512 * 1024 * 1024


STATE_FIELDS = ("fluidId", "blockId", "source", "amount", "waterlogged", "falling")


TRANSITIONS = (
    "changed",
    "newlyWet",
    "newlyDry",
    "flowToSource",
    "sourceToFlow",
    "amountChanged",
    "fluidReplacement",
    "fluidIdChanged",
    "waterlogged",
    "noLongerWaterlogged",
    "fallingChanged",
    "blockChanged",
    "outsideMappedBand",
    "mappedBandUnknown",
)


INTERPRETATION = (
    "Endpoint differences describe observed voxel states only. Elapsed server ticks "
    "are not scheduled fluid update counts. These snapshots cannot establish the "
    "exact sequence, cause, equilibrium, or absence of transient flow. Affected "
    "chunks with interrupted FULL/block-ticking coverage remain unresolved."
)


TRANSITION_SEMANTICS = dict(
    counting="Nonexclusive exact voxel transitions; changed includes retained dry block-ID changes.",
    amountChanged="Both endpoints are wet and their integer fluid amounts differ.",
    fluidReplacement="Both endpoints are wet and their fluid families differ; vanilla source/flow IDs share water or lava families.",
    outsideMappedBand="Complete stable mapped inputs place this changed fluid voxel outside bed < Y <= head; a null head means no mapped water.",
    mappedBandUnknown="Missing mapped support, a missing bed for an applicable head, or changed mapped metadata prevents band attribution.",
    partial="Resolved transition totals exclude interrupted chunks; unresolvedTransitions preserves their observed endpoint differences.",
)


def preflight(
    bounds, min_y, max_y_exclusive, *, halo_chunks: object = 2
) -> dict[str, Any]:
    bounds = block_bounds(bounds)
    lo = integer(min_y, "fluid minimum Y", -32768, 32767)
    hi = integer(max_y_exclusive, "fluid maximum Y", lo + 1, 32768)
    halo = integer(halo_chunks, "fluid halo chunks", 0, 8)
    columns = (bounds["maxXExclusive"] - bounds["minX"]) * (
        bounds["maxZExclusive"] - bounds["minZ"]
    )
    voxels = columns * (hi - lo)
    # Reserve both immutable snapshots and their run/encoding overhead before
    # launching a server. This limit is independent of the simulation duration.
    estimated = 2 * (voxels * 192 + columns * 1024)
    if (
        hi - lo > 4096
        or columns > MAX_COLUMNS
        or voxels > MAX_VOXELS
        or estimated > MAX_ESTIMATED_RETAINED_BYTES
    ):
        raise ValueError(
            f"Fluid endpoint observations exceed the pair memory/voxel budget: "
            f"{columns} columns, {voxels} voxels, {estimated} estimated bytes; "
            "choose smaller --block-bounds."
        )
    return dict(
        blockBounds=bounds,
        minY=lo,
        maxYExclusive=hi,
        haloChunks=halo,
        columnCount=columns,
        voxelCount=voxels,
        estimatedRetainedBytes=estimated,
        snapshotCount=2,
        tickingTicketRadius=1,
        additionalFullLoadHaloChunks=1,
        estimatedFullLoadChunks=(
            (bounds["maxXExclusive"] - 1) // 16
            - bounds["minX"] // 16
            + 1
            + 2 * (halo + 1)
        )
        * (
            (bounds["maxZExclusive"] - 1) // 16
            - bounds["minZ"] // 16
            + 1
            + 2 * (halo + 1)
        ),
        limits=dict(
            maxTicks=MAX_TICKS,
            maxColumns=MAX_COLUMNS,
            maxVoxels=MAX_VOXELS,
            maxCompressedBytes=MAX_COMPRESSED_BYTES,
            maxDecodedBytes=MAX_DECODED_BYTES,
            maxEstimatedRetainedBytes=MAX_ESTIMATED_RETAINED_BYTES,
        ),
    )
