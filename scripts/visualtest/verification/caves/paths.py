"""Verified paths operations for cave drainage."""

from __future__ import annotations

from .policy import MAX_PATH_STEPS
from .volume import _inside


def _passable(cell):
    return (
        cell is not None
        and cell["category"] in ("air", "plain-water")
        and cell["collision"] == "empty"
    )


def _ambiguous(cell):
    return cell is not None and (
        cell["category"] == "uncertain"
        or (
            cell["category"] in ("air", "plain-water", "solid")
            and cell["collision"] in ("partial", "unknown")
        )
    )


def _head(volume, index, carried):
    column = volume.column(index)
    mapped = column["mappedWaterSurfaceY"]
    if (
        mapped is not None
        and volume.metadata["minY"] <= mapped < volume.metadata["maxYExclusive"]
    ):
        carried = min(carried, mapped)
    return carried, min(carried, column["permittedWaterCeilingY"])


def _source_column_connected(volume, x, z, lower, upper):
    for y in range(lower, upper + 1):
        index = volume.index(x, y, z)
        cell = None if index is None else volume.cell(index)
        if cell is None or not _passable(cell) or cell["category"] != "plain-water":
            return False
    return True


def _neighbors(volume, index):
    x, y, z = volume.coordinate(index)
    for dx, dy, dz in (
        (-1, 0, 0),
        (1, 0, 0),
        (0, -1, 0),
        (0, 1, 0),
        (0, 0, -1),
        (0, 0, 1),
    ):
        coordinate = x + dx, y + dy, z + dz
        yield volume.index(*coordinate), coordinate


def _chain(predecessors, index):
    result = []
    while index >= 0:
        if len(result) >= MAX_PATH_STEPS:
            return None
        result.append(index)
        index = predecessors[index]
    result.reverse()
    return result


def _crossings(steps):
    result = []
    for i, (before, after) in enumerate(zip(steps, steps[1:]), 1):
        for axis in ("x", "z"):
            if before[axis] // 16 != after[axis] // 16:
                result.append(
                    {
                        "fromStep": i - 1,
                        "toStep": i,
                        "axis": axis.upper(),
                        "plane": max(before[axis], after[axis]),
                        "fromChunk": [before["x"] // 16, before["z"] // 16],
                        "toChunk": [after["x"] // 16, after["z"] // 16],
                    }
                )
    return result


def _path(volume, indexes, source, bed, identifier):
    head = source["initialHeadY"]
    steps = []
    for index in indexes:
        x, y, z = volume.coordinate(index)
        head, permitted = _head(volume, index, head)
        cell = volume.cell(index)
        steps.append(
            {
                "x": x,
                "y": y,
                "z": z,
                "carriedHeadY": head,
                "localCeilingY": volume.column(index)["permittedWaterCeilingY"],
                "highestPermittedY": permitted,
                "category": cell["category"],
                "blockId": cell["blockId"],
            }
        )
    return {
        "id": identifier,
        "source": source,
        "bed": bed,
        "cavity": {key: steps[-1][key] for key in ("x", "y", "z")},
        "steps": steps,
        "chunkCrossings": _crossings(steps),
    }


def replay_path(volume, path):
    """Independently replay all coordinates, heads and crossed chunk planes."""
    steps = path.get("steps")
    if not isinstance(steps, list) or not 2 <= len(steps) <= MAX_PATH_STEPS:
        raise ValueError("Cave route has an invalid step count")
    source = path["source"]
    bed = path["bed"]
    if not _inside(volume.metadata["blockBounds"], bed["x"], bed["z"]):
        raise ValueError("Cave route bed is outside scored interior columns")
    bed_index = volume.index(bed["x"], bed["y"], bed["z"])
    if bed_index is None or volume.column(bed_index) is None:
        raise ValueError("Cave route bed is unobserved")
    bed_column = volume.column(bed_index)
    if (
        bed["y"] != bed_column["effectiveSolidTopY"]
        or bed_column["mappedWaterSurfaceY"] is None
    ):
        raise ValueError("Cave route bed differs from its retained mapped bed")
    root = steps[0]
    if any(root[key] != source[key] for key in ("x", "y", "z")):
        raise ValueError("Cave route does not start at its observed water source")
    source_index = volume.index(source["x"], source["y"], source["z"])
    surface_index = volume.index(source["x"], source["observedSurfaceY"], source["z"])
    if source_index is None or surface_index is None:
        raise ValueError("Cave source lies outside observations")
    for index in (source_index, surface_index):
        cell = volume.cell(index)
        if (
            not _passable(cell)
            or cell["category"] != "plain-water"
            or (index == surface_index and not cell["source"])
        ):
            raise ValueError("Cave route source is not observed plain source water")
    above = volume.index(source["x"], source["observedSurfaceY"] + 1, source["z"])
    if (
        above is None
        or not _passable(volume.cell(above))
        or volume.cell(above)["category"] != "air"
    ):
        raise ValueError("Cave route source has no observed air above the surface")
    column = volume.column(source_index)
    mapped = column["mappedWaterSurfaceY"]
    if (
        mapped is None
        or source.get("mappedHeadY") != mapped
        or source["initialHeadY"] != min(source["observedSurfaceY"], mapped)
        or source["y"] != source["initialHeadY"]
        or source["y"] <= column["effectiveSolidTopY"]
        or source["y"] < bed["y"]
    ):
        raise ValueError(
            "Cave source head was not capped by observed and mapped surfaces"
        )
    if not _source_column_connected(
        volume, source["x"], source["z"], source["y"], source["observedSurfaceY"]
    ):
        raise ValueError(
            "Cave capped source is disconnected from the observed water surface"
        )
    head = source["initialHeadY"]
    seen = set()
    bed_seen = False
    for i, step in enumerate(steps):
        coordinate = tuple(step[key] for key in ("x", "y", "z"))
        if coordinate in seen:
            raise ValueError("Cave route repeats a voxel")
        seen.add(coordinate)
        index = volume.index(*coordinate)
        if (
            index is None
            or not _passable(volume.cell(index))
            or not volume.column(index)["waterDataComplete"]
        ):
            raise ValueError("Cave route crosses an unobserved or impermeable voxel")
        if (
            i
            and sum(abs(step[key] - steps[i - 1][key]) for key in ("x", "y", "z")) != 1
        ):
            raise ValueError("Cave route contains a non-face-adjacent step")
        head, permitted = _head(volume, index, head)
        if (
            step["y"] > permitted
            or step.get("carriedHeadY") != head
            or step.get("highestPermittedY") != permitted
            or step.get("localCeilingY")
            != volume.column(index)["permittedWaterCeilingY"]
            or step.get("category") != volume.cell(index)["category"]
            or step.get("blockId") != volume.cell(index)["blockId"]
        ):
            raise ValueError("Cave route violates retained head/collision evidence")
        bed_seen |= all(step[key] == path["bed"][key] for key in ("x", "y", "z"))
    if not bed_seen or steps[-1]["y"] >= path["bed"]["y"]:
        raise ValueError("Cave route does not cross its mapped bed into a lower cavity")
    if path.get("chunkCrossings") != _crossings(steps):
        raise ValueError("Cave route omits or misidentifies a crossed chunk plane")
    if any(path["cavity"].get(key) != steps[-1][key] for key in ("x", "y", "z")):
        raise ValueError("Cave cavity coordinate differs from its route endpoint")
    return True
