"""Half-open bounds and unique ownership of clamped global-grid samples."""

from __future__ import annotations

from typing import Any

from visualtest.runtime.files import integer

from .constants import (
    BOUND_KEYS,
    DENSE_GENERATION,
    MAX_REGIONAL_SAMPLES,
    MAX_TILED_SAMPLES,
    SPACINGS,
    TILED_STORAGE,
)


def block_bounds(value: object, *, max_extent: int = 512) -> dict[str, int]:
    if not isinstance(value, dict) or set(value) != set(BOUND_KEYS):
        raise ValueError("Bounds require minX,minZ,maxXExclusive,maxZExclusive")
    for key in BOUND_KEYS:
        integer(value[key], key, -(1 << 31), (1 << 31) - 1)
    for axis in ("X", "Z"):
        extent = value[f"max{axis}Exclusive"] - value[f"min{axis}"]
        if not 1 <= extent <= max_extent:
            raise ValueError(
                f"Preview bounds must span 1..{max_extent} blocks per axis"
            )
    return dict(value)


def regional_bounds(value: object) -> dict[str, int]:
    return block_bounds(value, max_extent=(1 << 31) - 1)


def grid_sample_limit(grid):
    storage = grid.get("storagePolicy")
    if storage is None:
        return MAX_REGIONAL_SAMPLES
    if storage != TILED_STORAGE or grid.get("blocksPerPixel") != 1:
        raise ValueError("Tiled block storage requires one native column per block")
    return MAX_TILED_SAMPLES


def dense_generation(plan):
    mode = plan.get("generationMode")
    storage = plan.get("globalGrid", {}).get("storagePolicy")
    if mode is None and storage is None:
        return False
    if (
        mode != DENSE_GENERATION
        or storage != TILED_STORAGE
        or plan.get("blocksPerPixel") != 1
    ):
        raise ValueError("Regional generation mode disagrees with native block storage")
    return True


def _sample_range(lower, upper, spacing, count, owner_lower, owner_upper):
    """Locate owner samples without allocating an axis-sized coordinate list."""

    def first_at_least(value):
        lo, hi = 0, count
        while lo < hi:
            middle = (lo + hi) // 2
            coordinate = min(upper - 1, lower + middle * spacing + spacing // 2)
            if coordinate < value:
                lo = middle + 1
            else:
                hi = middle
        return lo

    return first_at_least(owner_lower), first_at_least(owner_upper)


def tile_grid(
    receipt: dict[str, Any],
) -> tuple[dict[str, int], dict[str, int], dict[str, int]]:
    """Validate a retained tile's local shape and optional regional ownership."""
    bounds = block_bounds(receipt.get("blockBounds"))
    grid = receipt.get("grid")
    if (
        not isinstance(grid, dict)
        or type(grid.get("blocksPerPixel")) is not int
        or grid["blocksPerPixel"] not in SPACINGS
    ):
        raise ValueError("Unsupported preview sample spacing")
    spacing = grid["blocksPerPixel"]
    grid_sample_limit(grid)
    has_global = "globalGrid" in receipt
    if has_global != ("sampleWindow" in receipt):
        raise ValueError("Regional tiles require globalGrid and sampleWindow together")
    if has_global:
        global_grid = receipt["globalGrid"]
        if not isinstance(global_grid, dict):
            raise ValueError("Regional globalGrid must be an object")
        anchor = regional_bounds(global_grid.get("blockBounds"))
        width = (anchor["maxXExclusive"] - anchor["minX"] + spacing - 1) // spacing
        height = (anchor["maxZExclusive"] - anchor["minZ"] + spacing - 1) // spacing
        if (
            type(global_grid.get("blocksPerPixel")) is not int
            or global_grid["blocksPerPixel"] != spacing
            or type(global_grid.get("width")) is not int
            or global_grid["width"] != width
            or type(global_grid.get("height")) is not int
            or global_grid["height"] != height
            or width * height > grid_sample_limit(global_grid)
        ):
            raise ValueError(
                "Regional global grid dimensions or spacing are inconsistent"
            )
        window = receipt["sampleWindow"]
        keys = {"minColumn", "maxColumnExclusive", "minRow", "maxRowExclusive"}
        if not isinstance(window, dict) or set(window) != keys:
            raise ValueError(
                "Regional sampleWindow requires global row and column ranges"
            )
        for axis, count, lo_key, hi_key in (
            ("X", width, "minColumn", "maxColumnExclusive"),
            ("Z", height, "minRow", "maxRowExclusive"),
        ):
            lo, hi = bounds[f"min{axis}"], bounds[f"max{axis}Exclusive"]
            lower, upper = anchor[f"min{axis}"], anchor[f"max{axis}Exclusive"]
            if lo < lower or hi > upper:
                raise ValueError("Regional owner bounds extend outside the global grid")
            start, stop = _sample_range(lower, upper, spacing, count, lo, hi)
            if (
                type(window[lo_key]) is not int
                or type(window[hi_key]) is not int
                or window[lo_key] != start
                or window[hi_key] != stop
                or start == stop
            ):
                raise ValueError(
                    "Regional sample window differs from its physical owner bounds"
                )
        width = window["maxColumnExclusive"] - window["minColumn"]
        height = window["maxRowExclusive"] - window["minRow"]
    else:
        anchor = bounds
        width = (bounds["maxXExclusive"] - bounds["minX"] + spacing - 1) // spacing
        height = (bounds["maxZExclusive"] - bounds["minZ"] + spacing - 1) // spacing
        window = dict(
            minColumn=0, maxColumnExclusive=width, minRow=0, maxRowExclusive=height
        )
    if (
        type(grid.get("width")) is not int
        or grid["width"] != width
        or type(grid.get("height")) is not int
        or grid["height"] != height
    ):
        raise ValueError("Tile shape disagrees with bounds and sample spacing")
    if (
        type(grid.get("anchorX")) is not int
        or grid["anchorX"] != anchor["minX"]
        or type(grid.get("anchorZ")) is not int
        or grid["anchorZ"] != anchor["minZ"]
        or grid.get("sampleRule") != "clamped-cell-centre-v1"
        or grid.get("rowOrder") != "z-south-x-east"
    ):
        raise ValueError("Unsupported or inconsistent preview coordinate metadata")
    return bounds, anchor, window


def tile_axes(receipt: dict[str, Any]) -> tuple[list[int], list[int]]:
    _, anchor, window = tile_grid(receipt)
    spacing = receipt["grid"]["blocksPerPixel"]
    axes = [
        [
            min(
                anchor[f"max{axis}Exclusive"] - 1,
                anchor[f"min{axis}"] + i * spacing + spacing // 2,
            )
            for i in range(window[start], window[stop])
        ]
        for axis, start, stop in (
            ("X", "minColumn", "maxColumnExclusive"),
            ("Z", "minRow", "maxRowExclusive"),
        )
    ]
    return axes[0], axes[1]
