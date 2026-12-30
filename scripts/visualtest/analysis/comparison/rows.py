"""Stream global numeric rows independently of regional tile partitioning."""

from __future__ import annotations

from itertools import islice

from visualtest.maps.relief import mapped_water_decision
from visualtest.previews.bundle import tile_grid

from .bundles import SUPPORT, ComparisonBundle


def _tile_rows(tile, names):
    width = tile.receipt["grid"]["width"]
    window = tile_grid(tile.receipt)[2]
    fields = {name: tile.planes[name] for name in names if name in tile.planes}
    wanted = set(fields) | {plane.metadata["validity"] for plane in fields.values()}
    streams = {name: iter(tile.planes[name].iter_values()) for name in wanted}
    for row in range(window["minRow"], window["maxRowExclusive"]):
        values = {name: list(islice(stream, width)) for name, stream in streams.items()}
        if any(len(value) != width for value in values.values()):
            raise ValueError("Truncated numeric row during comparison")
        result = {}
        for name, plane in fields.items():
            data, codes = values[name], values[plane.metadata["validity"]]
            dictionary = plane.metadata.get("dictionary")
            if dictionary is not None:
                data = [
                    dictionary[value] if code == 1 else None
                    for value, code in zip(data, codes)
                ]
            elif name == "waterBodyKind":
                data = [
                    plane.metadata["codes"][str(value)] if code == 1 else None
                    for value, code in zip(data, codes)
                ]
            elif name == "oceanMask":
                data = ["ocean" if value else "land" for value in data]
            result[name] = data, codes
        yield row, window["minColumn"], result
    # Exhaust each iterator to perform its final CRC/hash/length checks.
    for stream in streams.values():
        if next(stream, None) is not None:
            raise ValueError("Unexpected extra numeric samples")


def iter_rows(parent: ComparisonBundle, names):
    """Yield one bounded global row, with holes explicit and no resampling."""
    pending = sorted(
        parent.tiles,
        key=lambda tile: (
            tile_grid(tile.receipt)[2]["minRow"],
            tile_grid(tile.receipt)[2]["minColumn"],
        ),
    )
    active, position = [], 0
    width = parent.grid["width"]
    for row in range(parent.grid["height"]):
        while (
            position < len(pending)
            and tile_grid(pending[position].receipt)[2]["minRow"] == row
        ):
            tile = pending[position]
            active.append(
                (_tile_rows(tile, names), tile_grid(tile.receipt)[2]["maxRowExclusive"])
            )
            position += 1
        result = {name: ([None] * width, bytearray(width)) for name in names}
        occupied = bytearray(width)
        for stream, _ in active:
            actual_row, column, fields = next(stream)
            if actual_row != row:
                raise ValueError("Numeric rows are out of global order")
            length = len(next(iter(fields.values()))[0]) if fields else 0
            if any(occupied[column : column + length]):
                raise ValueError("Comparison tiles overlap")
            occupied[column : column + length] = bytes([1]) * length
            for name, (values, codes) in fields.items():
                result[name][0][column : column + length] = values
                result[name][1][column : column + length] = bytes(codes)
        yield result
        remaining = []
        for stream, end in active:
            if end == row + 1:
                if next(stream, None) is not None:
                    raise ValueError("Tile exceeded its declared row span")
            else:
                remaining.append((stream, end))
        active = remaining


def _point(grid, column, row):
    bounds, spacing = grid["blockBounds"], grid["blocksPerPixel"]
    return dict(
        column=column,
        row=row,
        x=min(
            bounds["maxXExclusive"] - 1,
            bounds["minX"] + column * spacing + spacing // 2,
        ),
        z=min(
            bounds["maxZExclusive"] - 1, bounds["minZ"] + row * spacing + spacing // 2
        ),
    )


def _water(row, column, settings):
    def get(name):
        values, codes = row[name]
        return values[column] if codes[column] == 1 else None

    # Base support must be known before classifying an observed dry column.
    if any(
        row[name][1][column] == 0
        for name in (
            "effectiveSolidTopY",
            "oceanMask",
            "inlandWaterEnabled",
            "waterBodyKind",
            "mappedWaterSurfaceY",
        )
    ):
        return None, None, None
    enabled, kind = get("inlandWaterEnabled"), get("waterBodyKind")
    if enabled and kind in ("LAKE", "RIVER") and row["inlandWaterY"][1][column] == 0:
        return None, None, None
    decision = mapped_water_decision(
        get("effectiveSolidTopY"),
        None if get("oceanMask") is None else get("oceanMask") == "ocean",
        get("inlandWaterInterior"),
        {"NONE": 0, "LAKE": 1, "RIVER": 2}.get(kind or ""),
        get("inlandWaterY"),
        get("mappedWaterSurfaceY"),
        settings["sea_level"],
        settings["min_y"],
        settings["min_y"] + settings["height"],
        inland_enabled=enabled,
    )
    if decision.status not in (
        "dry",
        "eligible",
        "ineligible-band",
        "out-of-build-range",
    ):
        return None, None, None
    presence = "wet" if decision.eligible_surface is not None else "dry"
    return presence, decision.eligible_surface, decision.eligible_inland_surface


def _support(row, column):
    if row["terrainY"][1][column] != 1:
        return "unobserved"
    enabled, codes = row["inlandWaterEnabled"]
    if codes[column] == 1 and enabled[column] == 0:
        return "disabled"
    if any(row[name][1][column] != 1 for name in SUPPORT):
        return "unknown"
    return (
        "degraded"
        if any(row[name][0][column] == 0 for name in SUPPORT[1:])
        else "supported"
    )
