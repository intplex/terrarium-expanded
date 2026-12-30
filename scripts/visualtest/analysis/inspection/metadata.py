"""Shared inspection grid, overlap and public field-metadata policies."""

from __future__ import annotations

from visualtest.previews.bundle import (
    MAX_REGIONAL_SAMPLES,
    SPACINGS,
    integer,
    regional_bounds,
)
from visualtest.previews.bundle.grid import grid_sample_limit


def intersects(left, right):
    return (
        left["minX"] < right["maxXExclusive"]
        and right["minX"] < left["maxXExclusive"]
        and left["minZ"] < right["maxZExclusive"]
        and right["minZ"] < left["maxZExclusive"]
    )


def _grid(grid):
    if not isinstance(grid, dict):
        raise ValueError("Inspection source has no numeric grid")
    bounds = regional_bounds(grid.get("blockBounds"))
    spacing = integer(grid.get("blocksPerPixel"), "sample spacing", 1, 64)
    width = integer(grid.get("width"), "grid width", 1, MAX_REGIONAL_SAMPLES)
    height = integer(grid.get("height"), "grid height", 1, MAX_REGIONAL_SAMPLES)
    if (
        spacing not in SPACINGS
        or width * height > grid_sample_limit(grid)
        or width != (bounds["maxXExclusive"] - bounds["minX"] + spacing - 1) // spacing
        or height != (bounds["maxZExclusive"] - bounds["minZ"] + spacing - 1) // spacing
        or grid.get("sampleRule", "clamped-cell-centre-v1") != "clamped-cell-centre-v1"
        or grid.get("rowOrder", "z-south-x-east") != "z-south-x-east"
        or grid.get("anchorX", bounds["minX"]) != bounds["minX"]
        or grid.get("anchorZ", bounds["minZ"]) != bounds["minZ"]
    ):
        raise ValueError("Inspection grid has incompatible coordinates or dimensions")
    return {
        **grid,
        "blockBounds": bounds,
        "anchorX": bounds["minX"],
        "anchorZ": bounds["minZ"],
        "sampleRule": "clamped-cell-centre-v1",
        "rowOrder": "z-south-x-east",
    }


def _public_metadata(metadata):
    result = {
        key: value
        for key, value in metadata.items()
        if key in ("units", "type", "primitive", "role", "codes", "dictionary")
    }
    if metadata.get("dictionary") is not None:
        result["units"] = (
            "transition" if metadata.get("role") == "transition" else "registry-id"
        )
    return result
