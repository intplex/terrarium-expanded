"""Allocation-bounded native block ownership and separate static overview grids."""

from typing import TypedDict

from visualtest.previews.bundle.constants import (
    BOUND_KEYS,
    MAX_TILED_SAMPLES,
    SPACINGS,
    TILED_STORAGE,
)

BLOCK_SAMPLING = "virtual-block-columns-v1"
MAX_OVERVIEW_PIXELS = 1_048_576


class OverviewGrid(TypedDict):
    blockBounds: dict[str, int]
    width: int
    height: int
    blocksPerPixel: int


class NativeGrid(OverviewGrid):
    storagePolicy: str


def dense_grid(bounds: dict[str, int]) -> NativeGrid:
    width = bounds["maxXExclusive"] - bounds["minX"]
    height = bounds["maxZExclusive"] - bounds["minZ"]
    if width < 1 or height < 1 or width * height > MAX_TILED_SAMPLES:
        raise ValueError(
            "Block preview exceeds the bounded native-column budget; split the region"
        )
    return NativeGrid(
        blockBounds=bounds,
        width=width,
        height=height,
        blocksPerPixel=1,
        storagePolicy=TILED_STORAGE,
    )


def overview_grid(bounds: dict[str, int], minimum_spacing: int) -> OverviewGrid:
    """Static PNG size does not reduce native generation or coordinate precision."""
    for spacing in SPACINGS:
        if spacing < minimum_spacing:
            continue
        width = (bounds["maxXExclusive"] - bounds["minX"] + spacing - 1) // spacing
        height = (bounds["maxZExclusive"] - bounds["minZ"] + spacing - 1) // spacing
        if width * height <= MAX_OVERVIEW_PIXELS:
            return OverviewGrid(
                blockBounds=bounds,
                width=width,
                height=height,
                blocksPerPixel=spacing,
            )
    raise ValueError("Static overview exceeds its pixel budget; split the region")


def dense_tiles(bounds, aligned, tile_blocks):
    """Every column has one physical owner, including clipped negative edges."""
    columns = (
        aligned["maxXExclusive"] - aligned["minX"] + tile_blocks - 1
    ) // tile_blocks
    rows = (aligned["maxZExclusive"] - aligned["minZ"] + tile_blocks - 1) // tile_blocks
    if columns * rows > 4096:
        raise ValueError("Preview exceeds 4,096 physical tiles; split the region")
    tiles = []
    for iz, z in enumerate(
        range(aligned["minZ"], aligned["maxZExclusive"], tile_blocks)
    ):
        z0, z1 = max(z, bounds["minZ"]), min(z + tile_blocks, bounds["maxZExclusive"])
        if z0 >= z1:
            continue
        for ix, x in enumerate(
            range(aligned["minX"], aligned["maxXExclusive"], tile_blocks)
        ):
            x0, x1 = (
                max(x, bounds["minX"]),
                min(x + tile_blocks, bounds["maxXExclusive"]),
            )
            if x0 >= x1:
                continue
            tiles.append(
                dict(
                    id=f"tile-x{ix:04d}-z{iz:04d}",
                    gridX=ix,
                    gridZ=iz,
                    bounds=dict(zip(BOUND_KEYS, (x0, z0, x1, z1))),
                    sampleWindow=dict(
                        minColumn=x0 - bounds["minX"],
                        maxColumnExclusive=x1 - bounds["minX"],
                        minRow=z0 - bounds["minZ"],
                        maxRowExclusive=z1 - bounds["minZ"],
                    ),
                    retainedSamples=(x1 - x0) * (z1 - z0),
                    touchedSnapshots=((x1 - 1) // 16 - x0 // 16 + 1)
                    * ((z1 - 1) // 16 - z0 // 16 + 1),
                )
            )
    return tiles
