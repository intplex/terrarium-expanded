"""Mapped-water palettes, source uncertainty and observed-neighbour boundaries."""

from __future__ import annotations

from visualtest.maps.relief import ReliefRaster

NAMES = ("coastline", "water", "water-height", "bathymetry")
TYPE_STOPS = [
    {"type": "dry", "label": "Dry / no eligible mapped band", "color": "#d9caac"},
    {"type": "ocean", "label": "Ocean", "color": "#176ca6"},
    {"type": "LAKE", "label": "LAKE", "color": "#25a6a1"},
    {
        "type": "RIVER",
        "label": "RIVER (includes unresolved or oversized water bodies)",
        "color": "#6259c8",
    },
    {"type": "unresolved", "label": "Unresolved support", "color": "#ce4baf"},
]
TYPE_COLORS = {
    stop["type"]: tuple(bytes.fromhex(stop["color"][1:])) for stop in TYPE_STOPS
}
COAST_STOPS = [
    {"code": 0, "label": "Accepted non-ocean", "color": "#e3d7bc"},
    {"code": 1, "label": "Accepted ocean", "color": "#2477ac"},
]
UNCERTAINTY_FLAGS = {
    1: "effective solid top unobserved",
    2: "accepted ocean classification unobserved",
    4: "inland-water enablement unobserved",
    8: "water completeness unobserved",
    16: "water inputs incomplete",
    32: "source-water availability unobserved",
    64: "source-water data unavailable",
    128: "source-water pixel support unobserved",
    256: "source-water pixel unknown (including unknown seasonal data)",
    512: "water kind unobserved",
    1024: "mapped head unobserved",
    2048: "inland head unobserved for a non-NONE water kind",
    4096: "retained mapped candidate missing despite a production candidate",
    8192: "retained mapped candidate disagrees with the production candidate",
}
UNCERTAINTY_COLOR = "#d946b8"
CONVENTIONS = {
    "version": "mapped-water-maps-v1",
    "coordinates": "north up; X east; Z south; one PNG pixel per retained sample",
    "coast": "accepted oceanMask only; never inferred from height, biome or colour",
    "boundaries": "four-neighbour observed oceanMask transitions; drawn between adjacent sample cells, including tile seams; no frame or missing-neighbour edges",
    "coarseEdges": "an edge lies between the two retained sample coordinates; only native-resolution follow-up can resolve finer channels",
    "oceanCandidate": "sea_level - 1 when oceanMask is accepted and effectiveSolidTopY < sea_level - 1",
    "inlandCandidate": "retained inlandWaterY only with enabled inland water and non-NONE production waterBodyKind; interior alone cannot create a band",
    "mappedHead": "retained combined candidate, validated against production max(ocean candidate,inland candidate) and actual build-range/band eligibility",
    "bathymetry": "independent eligible ocean candidate minus effectiveSolidTopY; inland depth excluded even when masks overlap",
    "uncertainty": "optional separate aligned magenta overlay on observed samples only; pending tiles remain transparent; valid model numbers may coexist with incomplete source support",
    "waterTypeDisplay": "base colours show the production model type; unresolved model types and pending samples are transparent. Supported type counts remain separate from model counts",
    "dry": "no eligible mapped band; this does not identify a particular recovery or suppression action",
    "fluids": "mapped surface model only; actual blocks and fluid updates require Minecraft verification",
}


def _range(values):
    observed = [value for value in values if value is not None]
    return (
        {"min": min(observed), "max": max(observed)}
        if observed
        else {"min": None, "max": None}
    )


def _uncertainty(raster: ReliefRaster, i: int) -> int:
    flags = 0
    if raster.heights[i] is None:
        flags |= 1
    if raster.ocean_mask[i] is None:
        flags |= 2
    enabled = raster.inland_water_enabled[i]
    if enabled is None:
        flags |= 4
    if raster.water_body_kind[i] is None:
        flags |= 512
    if raster.validity["mappedWaterSurfaceY"][i] == 0:
        flags |= 1024
    if (
        enabled != 0
        and raster.water_body_kind[i] in (1, 2)
        and raster.validity["inlandWaterY"][i] == 0
    ):
        flags |= 2048
    # Disabled support is separate from unavailable inputs. True defaults in
    # disabled production samples do not certify a source-water tile read.
    if enabled != 0:
        for value, missing, incomplete in (
            (raster.water_data_complete[i], 8, 16),
            (raster.source_water_data_available[i], 32, 64),
            (raster.source_water_pixel_known[i], 128, 256),
        ):
            flags |= missing if value is None else incomplete if value == 0 else 0
    return flags


def coastline_edges(raster: ReliefRaster) -> tuple[list[int | None], list[int | None]]:
    """Transitions toward east/south, never around the frame or missing data."""
    east: list[int | None] = [None] * len(raster.ocean_mask)
    south: list[int | None] = [None] * len(raster.ocean_mask)
    for v in range(raster.height):
        for u in range(raster.width):
            i = v * raster.width + u
            mask = raster.ocean_mask[i]
            if mask is None:
                continue
            if u + 1 < raster.width and raster.ocean_mask[i + 1] is not None:
                east[i] = int(mask != raster.ocean_mask[i + 1])
            if (
                v + 1 < raster.height
                and raster.ocean_mask[i + raster.width] is not None
            ):
                south[i] = int(mask != raster.ocean_mask[i + raster.width])
    return east, south
