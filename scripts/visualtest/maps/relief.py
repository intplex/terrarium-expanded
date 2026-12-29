"""Offline relief arithmetic on retained, north-up production sample grids.

All elevations and distances are Minecraft blocks. Palettes do not participate
in numeric calculations. Reassembling the region with a newly available tile
recomputes its neighbours' derivatives rather than retaining seam edges.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence

from visualtest.maps.render_cache import lookup, retain
from visualtest.previews.bundle import (
    MAX_REGIONAL_SAMPLES,
    SPACINGS,
    VerifiedTile,
    tile_axes,
)

ELEVATION_VERSION = "profile-build-elevation-v1"
HEIGHT_VERSION = "build-range-grayscale-v1"
WATER_VERSION = "mapped-water-depth-v1"
SHADING_VERSION = "northwest-315-45-unit-v1"
MAX_RASTER_SAMPLES = MAX_REGIONAL_SAMPLES
WATER_STOPS = [
    {"depth": 0, "color": "#a8d8ea"},
    {"depth": 4, "color": "#78b8d9"},
    {"depth": 16, "color": "#3a90c1"},
    {"depth": 64, "color": "#236a9d"},
    {"depth": 256, "color": "#12385e"},
    {"depth": 1024, "color": "#0b203a"},
]
FIELD_ATTRIBUTES = {
    "effectiveSolidTopY": "heights",
    "terrainY": "terrain_heights",
    "mappedWaterSurfaceY": "mapped_water_heights",
    "inlandWaterY": "inland_water_heights",
    "oceanMask": "ocean_mask",
    "inlandWaterInterior": "inland_water_interior",
    "waterBodyKind": "water_body_kind",
    "inlandWaterEnabled": "inland_water_enabled",
    "waterDataComplete": "water_data_complete",
    "sourceWaterDataAvailable": "source_water_data_available",
    "sourceWaterPixelKnown": "source_water_pixel_known",
}


def _bounds(value: dict) -> dict:
    keys = ("minX", "minZ", "maxXExclusive", "maxZExclusive")
    if not isinstance(value, dict) or set(value) != set(keys):
        raise ValueError("Relief bounds require minX,minZ,maxXExclusive,maxZExclusive")
    if any(type(value[key]) is not int for key in keys):
        raise ValueError("Relief bounds must contain integer block coordinates")
    if any(value[f"min{axis}"] >= value[f"max{axis}Exclusive"] for axis in ("X", "Z")):
        raise ValueError("Relief bounds must have positive extents")
    return dict(value)


def _coordinates(bounds: dict, axis: str, spacing: int) -> list[int]:
    lower, upper = bounds[f"min{axis}"], bounds[f"max{axis}Exclusive"]
    return [
        min(upper - 1, lower + offset + spacing // 2)
        for offset in range(0, upper - lower, spacing)
    ]


def _plane(tile: VerifiedTile, name: str, samples: int) -> tuple[list, list]:
    """Ignore payload under every unobserved or inapplicable validity code."""
    if name not in tile.planes:
        return [None] * samples, [0] * samples
    plane = tile.planes[name]
    validity_name = plane.metadata.get("validity", "columnValid")
    if validity_name not in tile.planes:
        raise ValueError(f"Relief plane {name} requires retained {validity_name}")
    codes = list(tile.planes[validity_name].iter_values())
    values = list(plane.iter_values())
    if len(codes) != samples or len(values) != samples:
        raise ValueError(f"Relief plane {name} disagrees with its tile grid")
    if any(code not in (0, 1, 2) for code in codes):
        raise ValueError(f"Relief plane {name} has an invalid validity code")
    return [value if code == 1 else None for value, code in zip(values, codes)], codes


def tile_placement(tile: VerifiedTile, bounds: dict, spacing: int):
    """Map a tile's retained owner window onto an explicit regional grid."""
    local = _bounds(tile.receipt["blockBounds"])
    grid = tile.receipt["grid"]
    if grid["blocksPerPixel"] != spacing:
        raise ValueError("Relief tiles must share their retained sample spacing")
    for axis in ("X", "Z"):
        lo, hi = local[f"min{axis}"], local[f"max{axis}Exclusive"]
        if lo < bounds[f"min{axis}"] or hi > bounds[f"max{axis}Exclusive"]:
            raise ValueError("Relief tile extends outside the requested region")
        if "globalGrid" not in tile.receipt and (
            (lo - bounds[f"min{axis}"]) % spacing
            or (
                hi != bounds[f"max{axis}Exclusive"]
                and (hi - bounds[f"min{axis}"]) % spacing
            )
        ):
            raise ValueError(
                "Relief tile seam is not aligned to the region sample grid"
            )
    xs, zs = (
        tile_axes(tile.receipt)
        if "globalGrid" in tile.receipt
        else (_coordinates(local, "X", spacing), _coordinates(local, "Z", spacing))
    )
    if grid["width"] != len(xs) or grid["height"] != len(zs):
        raise ValueError("Relief tile shape disagrees with its block bounds")
    if (
        "globalGrid" in tile.receipt
        and tile.receipt["globalGrid"]["blockBounds"] == bounds
    ):
        window = tile.receipt["sampleWindow"]
        return window["minColumn"], window["minRow"]
    offset_x = (local["minX"] - bounds["minX"]) // spacing
    offset_z = (local["minZ"] - bounds["minZ"]) // spacing
    expected_xs = [
        min(
            bounds["maxXExclusive"] - 1,
            bounds["minX"] + (offset_x + u) * spacing + spacing // 2,
        )
        for u in range(len(xs))
    ]
    expected_zs = [
        min(
            bounds["maxZExclusive"] - 1,
            bounds["minZ"] + (offset_z + v) * spacing + spacing // 2,
        )
        for v in range(len(zs))
    ]
    if expected_xs != xs or expected_zs != zs:
        raise ValueError("Relief tiles do not share the region's sample coordinates")
    return offset_x, offset_z


def tile_destinations(tile: VerifiedTile, bounds: dict, width: int, spacing: int):
    offset_x, offset_z = tile_placement(tile, bounds, spacing)
    grid = tile.receipt["grid"]
    return [
        (offset_z + v) * width + offset_x + u
        for v in range(grid["height"])
        for u in range(grid["width"])
    ]


@dataclass(frozen=True)
class ReliefRaster:
    """A complete region grid with gaps, assembled without interpolation.

    Tile boundaries must fall on the region's cell grid. Only the actual region
    boundary may clip a final cell. ``block_bounds`` is required when absent
    outer tiles must remain gaps instead of becoming apparent outer edges.
    """

    bounds: dict
    grid: dict
    x_coordinates: list[int]
    z_coordinates: list[int]
    heights: list[int | None]
    terrain_heights: list[int | None]
    mapped_water_heights: list[int | None]
    inland_water_heights: list[int | None]
    ocean_mask: list[int | None]
    inland_water_interior: list[int | None]
    water_body_kind: list[int | None]
    inland_water_enabled: list[int | None]
    water_data_complete: list[int | None]
    source_water_data_available: list[int | None]
    source_water_pixel_known: list[int | None]
    validity: dict[str, list[int]]

    @property
    def width(self) -> int:
        return self.grid["width"]

    @property
    def height(self) -> int:
        return self.grid["height"]

    @classmethod
    def from_tiles(
        cls, tiles: Sequence[VerifiedTile], block_bounds: dict | None = None
    ) -> ReliefRaster:
        tiles = tuple(tiles)
        if not tiles:
            raise ValueError("Relief needs at least one verified tile")
        key = (
            "relief-raster",
            cls,
            tuple(id(tile) for tile in tiles),
            tuple(_bounds(block_bounds).items()) if block_bounds is not None else None,
        )
        if (cached := lookup(key)) is not None:
            return cached
        spacing = tiles[0].receipt["grid"]["blocksPerPixel"]
        if type(spacing) is not int or spacing not in SPACINGS:
            raise ValueError("Unsupported relief sample spacing")
        tile_bounds = [_bounds(tile.receipt["blockBounds"]) for tile in tiles]
        bounds = (
            _bounds(block_bounds)
            if block_bounds is not None
            else (
                tiles[0].receipt["globalGrid"]["blockBounds"]
                if "globalGrid" in tiles[0].receipt
                else {
                    "minX": min(bounds["minX"] for bounds in tile_bounds),
                    "minZ": min(bounds["minZ"] for bounds in tile_bounds),
                    "maxXExclusive": max(
                        bounds["maxXExclusive"] for bounds in tile_bounds
                    ),
                    "maxZExclusive": max(
                        bounds["maxZExclusive"] for bounds in tile_bounds
                    ),
                }
            )
        )
        width = (bounds["maxXExclusive"] - bounds["minX"] + spacing - 1) // spacing
        height = (bounds["maxZExclusive"] - bounds["minZ"] + spacing - 1) // spacing
        samples = width * height
        if samples > MAX_RASTER_SAMPLES:
            raise ValueError(
                f"Relief raster exceeds {MAX_RASTER_SAMPLES} retained samples"
            )
        xs = _coordinates(bounds, "X", spacing)
        zs = _coordinates(bounds, "Z", spacing)
        fields = {name: [None] * samples for name in FIELD_ATTRIBUTES}
        validity = {name: [0] * samples for name in FIELD_ATTRIBUTES}
        occupied = bytearray(samples)
        for tile, local in zip(tiles, tile_bounds):
            destinations = tile_destinations(tile, bounds, width, spacing)
            if any(occupied[index] for index in destinations):
                raise ValueError("Relief tiles overlap on the retained sample grid")
            for index in destinations:
                occupied[index] = 1
            if "effectiveSolidTopY" not in tile.planes:
                raise ValueError("Relief requires retained effectiveSolidTopY")
            for name in FIELD_ATTRIBUTES:
                values, codes = _plane(tile, name, len(destinations))
                for source, destination in enumerate(destinations):
                    fields[name][destination] = values[source]
                    validity[name][destination] = codes[source]
        raster = cls(
            bounds=bounds,
            grid={
                "width": width,
                "height": height,
                "blocksPerPixel": spacing,
                "anchorX": bounds["minX"],
                "anchorZ": bounds["minZ"],
                "sampleRule": "clamped-cell-centre-v1",
                "rowOrder": "z-south-x-east",
            },
            x_coordinates=xs,
            z_coordinates=zs,
            validity=validity,
            **{attribute: fields[name] for name, attribute in FIELD_ATTRIBUTES.items()},
        )
        return retain(key, raster)

    def gradients(self) -> tuple[list[float | None], list[float | None]]:
        """East and south finite differences in block Y per horizontal block.

        A central difference requires both opposite neighbours. One-sided
        differences occur only at the region's true outer edge; an interior
        hole cannot create a false one-sided derivative.
        """
        dx: list[float | None] = [None] * len(self.heights)
        dz: list[float | None] = [None] * len(self.heights)
        for v in range(self.height):
            for u in range(self.width):
                index = v * self.width + u
                if self.heights[index] is None:
                    continue
                if self.width > 1:
                    lo, hi = max(0, u - 1), min(self.width - 1, u + 1)
                    left = self.heights[v * self.width + lo]
                    right = self.heights[v * self.width + hi]
                    if left is not None and right is not None:
                        dx[index] = (right - left) / (
                            self.x_coordinates[hi] - self.x_coordinates[lo]
                        )
                if self.height > 1:
                    lo, hi = max(0, v - 1), min(self.height - 1, v + 1)
                    north = self.heights[lo * self.width + u]
                    south = self.heights[hi * self.width + u]
                    if north is not None and south is not None:
                        dz[index] = (south - north) / (
                            self.z_coordinates[hi] - self.z_coordinates[lo]
                        )
        return dx, dz


def slope_degrees(dx: float | None, dz: float | None) -> float | None:
    if dx is None or dz is None:
        return None
    return math.degrees(math.atan(math.hypot(dx, dz)))


def hillshade(dx: float | None, dz: float | None) -> float | None:
    """Lambertian unit normal, azimuth 315°, altitude 45°, vertical scale 1.

    X is east and Z is south, so the northwest light has components
    (-.5, sqrt(.5), -.5). This matches WorldDiagnostics' historical arithmetic.
    """
    if dx is None or dz is None:
        return None
    return max(
        0.0,
        (dx * 0.5 + math.sqrt(0.5) + dz * 0.5) / math.sqrt(dx * dx + 1 + dz * dz),
    )


def _build_range(min_y: int, max_y: int) -> tuple[int, int]:
    if type(min_y) is not int or type(max_y) is not int or min_y >= max_y:
        raise ValueError("Relief build range requires integer minY < maxYExclusive")
    return min_y, max_y - 1


def _rgb(color: str) -> tuple[int, int, int]:
    red, green, blue = bytes.fromhex(color.removeprefix("#"))
    return red, green, blue


def _interpolate(value: float, stops: Sequence[dict], key: str) -> tuple[int, int, int]:
    if not stops:
        raise ValueError("Relief color ramp requires at least one stop")
    if value <= stops[0][key]:
        return _rgb(stops[0]["color"])
    for left, right in zip(stops, stops[1:]):
        if value <= right[key]:
            fraction = (value - left[key]) / (right[key] - left[key])
            return tuple(
                math.floor(a + (b - a) * fraction + 0.5)
                for a, b in zip(_rgb(left["color"]), _rgb(right["color"]))
            )
    return _rgb(stops[-1]["color"])


def height_color(y: int, min_y: int, max_y: int) -> tuple[int, int, int]:
    lower, upper = _build_range(min_y, max_y)
    fraction = (y - lower) / (upper - lower) if upper > lower else 0
    gray = math.floor(min(1, max(0, fraction)) * 255 + 0.5)
    return gray, gray, gray


def elevation_stops(min_y: int, max_y: int, sea_level: int) -> list[dict]:
    """Fixed profile/build-range stops; ``max_y`` is exclusive.

    The sea-level reference is clamped into the build range. Above it, the
    versioned color stops occur at 0, 18, 38, 65, 82 and 100 percent of the
    remaining build range, rounded half up. Duplicate stops in narrow ranges
    take the higher elevation color. No sampled extrema are consulted.
    """
    lower, upper = _build_range(min_y, max_y)
    if type(sea_level) is not int:
        raise ValueError("Relief sea level must be an integer block Y")
    sea = min(upper, max(lower, sea_level))
    span = upper - sea
    stops = {lower: "#315e35"}
    for fraction, color in (
        (0.0, "#75a65b"),
        (0.18, "#a6b66b"),
        (0.38, "#c2aa67"),
        (0.65, "#8b694b"),
        (0.82, "#b3a28a"),
        (1.0, "#f1eee5"),
    ):
        stops[sea + math.floor(span * fraction + 0.5)] = color
    return [{"y": y, "color": stops[y]} for y in sorted(stops)]


def elevation_color(y: int, stops: Sequence[dict]) -> tuple[int, int, int]:
    return _interpolate(y, stops, "y")


def water_color(depth: float) -> tuple[int, int, int]:
    """Shared fixed block-depth ramp for topography and future water maps."""
    return _interpolate(depth, WATER_STOPS, "depth")


def shade_color(
    color: tuple[int, int, int], intensity: float | None
) -> tuple[int, int, int]:
    if intensity is None:
        return color
    factor = 0.55 + 0.45 * min(1, max(0, intensity))
    red, green, blue = (math.floor(component * factor + 0.5) for component in color)
    return red, green, blue


@dataclass(frozen=True)
class MappedWaterDecision:
    """Production candidates, eligible bands and retained-head validation.

    The ocean-only band remains separate even when an inland candidate is
    higher. Neither a candidate nor an eligible band establishes placed fluids.
    ``status`` describes the retained combined head, not a recovery action.
    """

    ocean_candidate: int | None
    inland_candidate: int | None
    combined_candidate: int | None
    eligible_surface: int | None
    eligible_ocean_surface: int | None
    eligible_inland_surface: int | None
    status: str


def mapped_water_decision(
    bed: int | None,
    ocean: bool | int | None,
    interior: bool | int | None,
    kind: int | None,
    inland_head: int | None,
    stored_surface: int | None,
    sea_level: int,
    min_y: int,
    max_y: int,
    *,
    inland_enabled: bool | int | None = True,
) -> MappedWaterDecision:
    """Keep ocean, inland and combined candidates independently inspectable.

    Mirrors ``MappedWaterPolicy`` and the producer's valid inland-head rule.
    Interior classification is retained for consumers but cannot create a band
    or suppress an already resolved production head. ``max_y`` is exclusive.
    An ocean band needs its classified bed below sea level minus one and an
    in-range head; its bed may lie below the build range. An inland band also
    requires the bed in range, matching ``hasInlandWaterBand``. Ineligible or
    out-of-range stored candidates are unpainted, rather than being clamped
    into a fictional band. These are mapped candidates, not fluids.
    """
    ocean_head = (
        sea_level - 1
        if ocean is not None and ocean and bed is not None and bed < sea_level - 1
        else None
    )
    inland_head = (
        inland_head
        if inland_enabled and kind in (1, 2) and inland_head is not None
        else None
    )
    candidates = [head for head in (ocean_head, inland_head) if head is not None]
    combined = (
        max(candidates)
        if candidates and bed is not None and ocean is not None
        else None
    )
    eligible_ocean = (
        ocean_head if ocean_head is not None and min_y <= ocean_head < max_y else None
    )
    eligible_inland = (
        inland_head
        if (
            inland_head is not None
            and bed is not None
            and min_y <= bed < max_y
            and min_y <= inland_head < max_y
            and bed < inland_head
        )
        else None
    )
    if bed is None or ocean is None:
        status = "unobserved"
    elif stored_surface is None:
        status = "dry" if combined is None else "missing-candidate"
    elif stored_surface != combined:
        status = "inconsistent-candidate"
    elif not min_y <= stored_surface < max_y:
        status = "out-of-build-range"
    elif stored_surface not in (eligible_ocean, eligible_inland):
        status = "ineligible-band"
    else:
        status = "eligible"
    return MappedWaterDecision(
        ocean_candidate=ocean_head,
        inland_candidate=inland_head,
        combined_candidate=combined,
        eligible_surface=stored_surface if status == "eligible" else None,
        eligible_ocean_surface=eligible_ocean,
        eligible_inland_surface=eligible_inland,
        status=status,
    )


def mapped_water_surface(
    bed: int | None,
    ocean: bool | int | None,
    interior: bool | int | None,
    kind: int | None,
    inland_head: int | None,
    stored_surface: int | None,
    sea_level: int,
    min_y: int,
    max_y: int,
    *,
    inland_enabled: bool | int | None = True,
) -> int | None:
    """Return the stored eligible combined head, preserving historical readers."""
    return mapped_water_decision(
        bed,
        ocean,
        interior,
        kind,
        inland_head,
        stored_surface,
        sea_level,
        min_y,
        max_y,
        inland_enabled=inland_enabled,
    ).eligible_surface
