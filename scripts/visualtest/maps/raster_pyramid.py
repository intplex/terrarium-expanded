"""Coarse presentation pixels from original retained-sample footprint weights."""

from array import array
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass

UNKNOWN = 255
LAND = 0
WATER_TYPES = (1, 2, 3)
SEMANTIC_POLICY = "retained-footprint-majority-v1"
OVERVIEW_NOTE = (
    "Water overviews require a strict majority of sampled cell footprints; ties show land. "
    "Water coverage between sample points is unmeasured."
)


@dataclass(frozen=True)
class RasterLevel:
    width: int
    height: int
    pixels: bytes | bytearray


@dataclass
class _Support:
    areas: list[array]
    colors: list[array]


def _axis_pairs(values):
    return [sum(values[index : index + 2]) for index in range(0, len(values), 2)]


def _nearest_half(level):
    width, height = (level.width + 1) // 2, (level.height + 1) // 2
    pixels = bytearray(width * height * 4)
    for row in range(height):
        for column in range(width):
            source = ((row * 2) * level.width + column * 2) * 4
            destination = (row * width + column) * 4
            pixels[destination : destination + 4] = level.pixels[source : source + 4]
    return RasterLevel(width, height, pixels)


def _majority_half(level, mask, columns, rows, previous, palette, sampled):
    next_columns, next_rows = _axis_pairs(columns), _axis_pairs(rows)
    width, height = len(next_columns), len(next_rows)
    count = width * height
    support = _Support(
        [array("Q", [0]) * count for _ in range(4)],
        [array("Q", [0]) * count for _ in range(6)],
    )
    pixels = bytearray(count * 4)
    for row in range(height):
        for column in range(width):
            destination = row * width + column
            for y in range(row * 2, min(level.height, row * 2 + 2)):
                for x in range(column * 2, min(level.width, column * 2 + 2)):
                    source = y * level.width + x
                    if previous is not None:
                        for kind in range(4):
                            support.areas[kind][destination] += previous.areas[kind][
                                source
                            ]
                        for channel in range(6):
                            support.colors[channel][destination] += previous.colors[
                                channel
                            ][source]
                    else:
                        kind = mask[source]
                        if kind == UNKNOWN or level.pixels[source * 4 + 3] != 255:
                            continue
                        area = columns[x] * rows[y]
                        support.areas[kind][destination] += area
                        group = 0 if kind == LAND else 3
                        for channel in range(3):
                            support.colors[group + channel][destination] += (
                                level.pixels[source * 4 + channel] * area
                            )
            total = next_columns[column] * next_rows[row]
            known = sum(values[destination] for values in support.areas)
            if known == 0 or not sampled and known != total:
                continue
            if sampled:
                total = known
            water = sum(support.areas[kind][destination] for kind in WATER_TYPES)
            wet = water * 2 > total
            if palette is not None:
                kind = (
                    max(
                        WATER_TYPES, key=lambda value: support.areas[value][destination]
                    )
                    if wet
                    else LAND
                )
                color = palette[kind]
            else:
                area = water if wet else support.areas[LAND][destination]
                group = 3 if wet else 0
                color = tuple(
                    (support.colors[group + channel][destination] * 2 + area)
                    // (area * 2)
                    for channel in range(3)
                )
            pixels[destination * 4 : destination * 4 + 4] = bytes(color) + b"\xff"
    return RasterLevel(width, height, pixels), support, next_columns, next_rows


def raster_levels(
    pixels: bytes | bytearray,
    width: int,
    height: int,
    *,
    max_edge: int = 256,
    semantic_mask: bytes | bytearray | None = None,
    column_widths: Sequence[int] | None = None,
    row_heights: Sequence[int] | None = None,
    palette: Mapping[int, Sequence[int]] | None = None,
    sampled: bool = False,
) -> Iterator[RasterLevel]:
    """Keep native pixels exact; never vote on previously thresholded classes.

    Semantic codes are land/dry=0, ocean=1, lake=2, river=3, unknown=255.
    A coarse cell is transparent if any represented native support is missing.
    Water requires strictly more than half its complete native footprint area;
    ties use land. Footprints describe retained samples, not measured coverage
    between them. Nonsemantic layers retain nearest-neighbour presentation.
    """
    if width < 1 or height < 1 or max_edge < 1 or len(pixels) != width * height * 4:
        raise ValueError("Pyramid requires a positive RGBA raster")
    columns = list(column_widths) if column_widths is not None else [1] * width
    rows = list(row_heights) if row_heights is not None else [1] * height
    if (
        len(columns) != width
        or len(rows) != height
        or any(type(value) is not int or value < 1 for value in [*columns, *rows])
    ):
        raise ValueError("Pyramid footprint axes differ from the native raster")
    if semantic_mask is not None and (
        len(semantic_mask) != width * height
        or any(value not in (0, 1, 2, 3, UNKNOWN) for value in semantic_mask)
    ):
        raise ValueError("Invalid native semantic mask")
    if palette is not None and any(
        kind not in palette
        or len(palette[kind]) != 3
        or any(
            type(value) is not int or not 0 <= value <= 255 for value in palette[kind]
        )
        for kind in (LAND, *WATER_TYPES)
    ):
        raise ValueError("Semantic palette requires four RGB colors")
    level, support = RasterLevel(width, height, pixels), None
    yield level
    while level.width > max_edge or level.height > max_edge:
        if semantic_mask is None:
            level = _nearest_half(level)
        else:
            level, support, columns, rows = _majority_half(
                level, semantic_mask, columns, rows, support, palette, sampled
            )
        yield level
