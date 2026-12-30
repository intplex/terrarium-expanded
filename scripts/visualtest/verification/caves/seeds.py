"""Verified search operations for cave drainage."""

from __future__ import annotations

from .paths import (
    _ambiguous,
    _passable,
    _source_column_connected,
)
from .volume import _inside


def seed_sources(volume, best, predecessors, queue):
    """Classify scored beds and seed only connected observed surface sources."""
    sources = {}
    candidates = []
    statuses = dict.fromkeys(("blocked", "open", "submerged", "uncertain"), 0)
    interior_count = 0
    for ci, column in enumerate(volume.columns):
        if column is None:
            continue
        x, z = column["x"], column["z"]
        bed = column["effectiveSolidTopY"]
        mapped = column["mappedWaterSurfaceY"]
        interior = _inside(volume.metadata["blockBounds"], x, z)
        interior_count += interior
        if interior and mapped is not None:
            index = volume.index(x, bed, z)
            cell = None if index is None else volume.cell(index)
            if not column["waterDataComplete"] or cell is None or _ambiguous(cell):
                status = "uncertain"
            elif _passable(cell):
                status = "open" if cell["category"] == "air" else "submerged"
            else:
                status = "blocked"
            statuses[status] += 1
            candidates.append(
                {
                    "x": x,
                    "z": z,
                    "values": {
                        "bedStatus": status,
                        "routeObserved": False,
                        "mappedWaterSurfaceY": mapped,
                        "effectiveSolidTopY": bed,
                    },
                    "details": {
                        "reason": "bed-observed"
                        if status != "uncertain"
                        else "bed-or-source-policy-uncertain"
                    },
                }
            )
        if (
            not column["waterDataComplete"]
            or mapped is None
            or not volume.metadata["minY"] <= mapped < volume.metadata["maxYExclusive"]
        ):
            continue
        # A deep source inside a submerged cavity must not become a surface seed.
        for y in range(
            volume.metadata["maxYExclusive"] - 2,
            max(bed, volume.metadata["minY"] - 1),
            -1,
        ):
            index = ci * volume.height + y - volume.metadata["minY"]
            cell = volume.cell(index)
            if (
                not _passable(cell)
                or cell["category"] != "plain-water"
                or not cell["source"]
            ):
                continue
            above = volume.cell(index + 1)
            if (
                above is None
                or above["category"] != "air"
                or above["collision"] != "empty"
            ):
                continue
            head = min(y, mapped)
            if head <= bed:
                break
            root = volume.index(x, head, z)
            root_cell = volume.cell(root)
            if not _passable(root_cell) or root_cell["category"] != "plain-water":
                break
            if not _source_column_connected(volume, x, z, head, y):
                # A lower isolated pool cannot replace the upper surface.
                break
            if head > best[root]:
                best[root] = head
                predecessors[root] = -1
                sources[root] = {
                    "x": x,
                    "y": head,
                    "z": z,
                    "observedSurfaceY": y,
                    "mappedHeadY": mapped,
                    "initialHeadY": head,
                }
                queue.push(root)
            break
    return sources, candidates, statuses, interior_count
