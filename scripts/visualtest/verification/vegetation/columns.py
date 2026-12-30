"""Verified reader operations for vegetation."""

from __future__ import annotations

from visualtest.previews.bundle import integer

from .classification import _id
from .policy import (
    CATEGORIES,
)


def validate_column(row, position, b, lo, hi, width, resolved, excluded):
    """Validate one exact scored column and all overlapping plant measurements."""
    if not isinstance(row, dict):
        raise ValueError("Vegetation column must be an object")
    x, z = b["minX"] + position % width, b["minZ"] + position // width
    if (
        type(row.get("x")) is not int
        or type(row.get("z")) is not int
        or (row["x"], row["z"]) != (x, z)
    ):
        raise ValueError(
            "Vegetation rows must cover each scored pixel once in north-up row-major order"
        )
    _id(row.get("biomeId"), "biome")
    integer(row.get("sampleY"), "vegetation biome sample Y", lo, hi - 1)
    visible = row.get("visibleY")
    if visible is None:
        if row.get("visibleBlockId") is not None:
            raise ValueError("Vegetation absent visible height has a block ID")
    else:
        integer(visible, "vegetation visible Y", lo, hi - 1)
        _id(row.get("visibleBlockId"), "visible block")
    ground = row.get("groundY")
    if type(row.get("unknownGround")) is not bool or row["unknownGround"] != (
        ground is None
    ):
        raise ValueError("Vegetation ground availability differs")
    if ground is None:
        if row.get("groundBlockId") is not None or any(
            row.get(k) is not None
            for k in (
                "categories",
                "highestPlantCategory",
                "highestPlantY",
                "highestPlantBlockId",
                "canopyHeight",
                "waterloggedVoxels",
                "unmatchedCover",
            )
        ):
            raise ValueError(
                "Vegetation above-ground metrics must be unavailable for unknown ground"
            )
        return
    integer(ground, "vegetation ground Y", lo, hi - 1)
    _id(row.get("groundBlockId"), "ground block")
    if visible is None or visible < ground:
        raise ValueError("Vegetation ground exceeds visible height")
    capacity = hi - ground - 1
    categories = row.get("categories")
    if not isinstance(categories, dict) or set(categories) != set(CATEGORIES):
        raise ValueError("Vegetation column requires every category")
    present = []
    for name in CATEGORIES:
        value = categories[name]
        if not isinstance(value, dict):
            raise ValueError("Vegetation category measurement must be an object")
        count = integer(
            value.get("voxelCount"), "vegetation category voxels", 0, capacity
        )
        integer(
            value.get("waterloggedVoxels"),
            "vegetation category waterlogging",
            0,
            count,
        )
        if not count:
            if (
                value.get("highestY") is not None
                or value.get("highestBlockId") is not None
            ):
                raise ValueError("Vegetation empty category has a highest block")
            continue
        highest = integer(
            value.get("highestY"),
            "vegetation category highest Y",
            ground + 1,
            visible,
        )
        if (
            value.get("highestBlockId") not in resolved[name]
            or count > highest - ground
        ):
            raise ValueError(
                "Vegetation category block ID or voxel count differs from its height/policy"
            )
        present.append((highest, name, value["highestBlockId"]))
    for y, name, identifier in present:
        for other_name, other in categories.items():
            if identifier in resolved[other_name] and (
                other["highestY"] is None or other["highestY"] < y
            ):
                raise ValueError(
                    "Vegetation category overlap is missing an observed tagged block"
                )
            if other["highestY"] == y and other["highestBlockId"] != identifier:
                raise ValueError(
                    "Vegetation highest blocks disagree at the same column Y"
                )
    highest = (
        max(present, key=lambda item: (item[0], -CATEGORIES.index(item[1])))
        if present
        else (None, None, None)
    )
    if highest[0] is not None:
        integer(
            row.get("highestPlantY"),
            "vegetation highest plant Y",
            ground + 1,
            visible,
        )
    if (
        row.get("highestPlantY"),
        row.get("highestPlantCategory"),
        row.get("highestPlantBlockId"),
    ) != highest:
        raise ValueError(
            "Vegetation highest plant differs from category heights or precedence"
        )
    leaves = categories["leaves"]["highestY"]
    if leaves is not None:
        integer(row.get("canopyHeight"), "vegetation canopy height", 1, capacity)
    if row.get("canopyHeight") != (None if leaves is None else leaves - ground):
        raise ValueError("Vegetation canopy height differs from leaf Y minus ground Y")
    waterlogged = integer(
        row.get("waterloggedVoxels"),
        "vegetation unique waterlogged voxels",
        0,
        capacity,
    )
    if (
        not max(c["waterloggedVoxels"] for c in categories.values())
        <= waterlogged
        <= sum(c["waterloggedVoxels"] for c in categories.values())
    ):
        raise ValueError(
            "Vegetation unique waterlogged count differs from overlapping categories"
        )
    unmatched = row.get("unmatchedCover")
    if not isinstance(unmatched, dict) or len(unmatched) > 4096:
        raise ValueError("Vegetation unmatched cover exceeds its ID budget")
    for identifier, value in unmatched.items():
        _id(identifier, "unmatched cover")
        if (
            identifier in excluded
            or any(identifier in ids for ids in resolved.values())
            or not isinstance(value, dict)
        ):
            raise ValueError("Vegetation unmatched cover is classified or excluded")
        highest = integer(
            value.get("highestY"), "unmatched cover Y", ground + 1, visible
        )
        integer(value.get("voxelCount"), "unmatched cover voxels", 1, highest - ground)
    if (
        max(value["voxelCount"] for value in categories.values())
        + sum(value["voxelCount"] for value in unmatched.values())
        > capacity
    ):
        raise ValueError(
            "Vegetation classified and unmatched counts exceed observed above-ground capacity"
        )
