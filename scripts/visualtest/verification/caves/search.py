"""Verified search operations for cave drainage."""

from __future__ import annotations

from array import array

from visualtest.previews.bundle import integer

from .paths import (
    _ambiguous,
    _chain,
    _head,
    _neighbors,
    _passable,
    _path,
    replay_path,
)
from .policy import MAX_PATH_STEPS, MAX_PATHS, NO_HEAD, POLICY_VERSION
from .seeds import seed_sources
from .volume import _inside


class _Queue:
    """One slot per voxel, including repeated greatest-head improvements."""

    def __init__(self, count):
        self.items = array("i", [0]) * count
        self.queued = bytearray(count)
        self.first = self.last = self.count = 0

    def push(self, index):
        if not self.queued[index]:
            self.items[self.last] = index
            self.last = (self.last + 1) % len(self.items)
            self.count += 1
            self.queued[index] = 1

    def pop(self):
        index = self.items[self.first]
        self.first = (self.first + 1) % len(self.items)
        self.count -= 1
        self.queued[index] = 0
        return index

    def clear(self):
        while self.count:
            self.pop()


def analyze_volume(volume, *, max_visits=None, max_paths=MAX_PATHS):
    """Find source-to-bed-to-lower-air routes using greatest admissible heads."""
    count = len(volume.cells)
    max_visits = (
        count * 4
        if max_visits is None
        else integer(max_visits, "cave search visits", 0, count * 16)
    )
    max_paths = integer(max_paths, "cave retained paths", 1, MAX_PATHS)
    best = array("i", [NO_HEAD]) * count
    predecessors = array("i", [-1]) * count
    queue = _Queue(count)
    sources, candidates, statuses, interior_count = seed_sources(
        volume, best, predecessors, queue
    )
    visits = 0
    edges = ambiguous = 0
    edge_examples = []
    reasons = set()
    if any(
        column is not None
        and _inside(volume.metadata["blockBounds"], column["x"], column["z"])
        and not column["waterDataComplete"]
        for column in volume.columns
    ):
        reasons.add("unavailable-mapped-water-policy")
    if not candidates:
        queue.clear()

    def admissible(neighbor, coordinate, head):
        nonlocal edges, ambiguous
        if coordinate[1] > head:
            return None
        if neighbor is None or volume.column(neighbor) is None:
            edges += 1
            if len(edge_examples) < 16:
                edge_examples.append(dict(zip(("x", "y", "z"), coordinate)))
            return None
        if not volume.column(neighbor)["waterDataComplete"]:
            ambiguous += 1
            return None
        carried, permitted = _head(volume, neighbor, head)
        if coordinate[1] > permitted:
            return None
        cell = volume.cell(neighbor)
        if _ambiguous(cell):
            ambiguous += 1
        return carried if _passable(cell) else None

    while queue.count and visits < max_visits:
        current = queue.pop()
        visits += 1
        for neighbor, coordinate in _neighbors(volume, current):
            carried = admissible(neighbor, coordinate, best[current])
            if carried is not None and carried > best[neighbor]:
                best[neighbor] = carried
                predecessors[neighbor] = current
                queue.push(neighbor)
    if queue.count:
        reasons.add("search-visit-budget-exhausted")
    queue.clear()
    suffix_heads = suffix_predecessors = marks = None
    generation = 0
    paths = []
    reachable_beds = sum(
        candidate["values"]["bedStatus"] in ("open", "submerged")
        and best[
            volume.index(
                candidate["x"],
                candidate["values"]["effectiveSolidTopY"],
                candidate["z"],
            )
        ]
        != NO_HEAD
        for candidate in candidates
    )
    for candidate in candidates:
        if candidate["values"]["bedStatus"] not in ("open", "submerged"):
            continue
        x, z = candidate["x"], candidate["z"]
        bed_y = candidate["values"]["effectiveSolidTopY"]
        bed_index = volume.index(x, bed_y, z)
        if best[bed_index] == NO_HEAD:
            continue
        if visits >= max_visits:
            reasons.add("search-visit-budget-exhausted")
            break
        if len(paths) >= max_paths:
            reasons.add("retained-path-budget-exhausted")
            candidate["details"]["reason"] = "route-enumeration-budget-exhausted"
            continue
        if suffix_heads is None:
            suffix_heads = array("i", [NO_HEAD]) * count
            suffix_predecessors = array("i", [-1]) * count
            marks = array("I", [0]) * count
        assert suffix_predecessors is not None and marks is not None
        # Avoid a prefix which reaches the bed through the lower cavity first.
        # Other columns may dip beneath a dry roof and rise again.
        generation += 1
        for root, source in sources.items():
            if source["y"] < bed_y:
                continue
            marks[root] = generation
            suffix_heads[root] = source["initialHeadY"]
            suffix_predecessors[root] = -1
            queue.push(root)
        while queue.count and visits < max_visits:
            current = queue.pop()
            visits += 1
            for neighbor, coordinate in _neighbors(volume, current):
                if coordinate[0] == x and coordinate[2] == z and coordinate[1] < bed_y:
                    continue
                carried = admissible(neighbor, coordinate, suffix_heads[current])
                if carried is not None and (
                    marks[neighbor] != generation or carried > suffix_heads[neighbor]
                ):
                    marks[neighbor] = generation
                    suffix_heads[neighbor] = carried
                    suffix_predecessors[neighbor] = current
                    queue.push(neighbor)
        if queue.count:
            reasons.add("search-visit-budget-exhausted")
        queue.clear()
        if marks[bed_index] != generation:
            reasons.add("route-prefix-enumeration-incomplete")
            continue
        prefix = _chain(suffix_predecessors, bed_index)
        if prefix is None:
            reasons.add("path-step-budget-exhausted")
            continue
        prefix_head = suffix_heads[bed_index]
        generation += 1
        forbidden = set(prefix[:-1])
        suffix_heads[bed_index] = prefix_head
        suffix_predecessors[bed_index] = -1
        marks[bed_index] = generation
        queue.push(bed_index)
        goal = None
        while queue.count and visits < max_visits:
            current = queue.pop()
            visits += 1
            if volume.coordinate(current)[1] < bed_y:
                goal = current
                break
            for neighbor, coordinate in _neighbors(volume, current):
                carried = admissible(neighbor, coordinate, suffix_heads[current])
                if (
                    carried is not None
                    and neighbor not in forbidden
                    and (
                        marks[neighbor] != generation
                        or carried > suffix_heads[neighbor]
                    )
                ):
                    marks[neighbor] = generation
                    suffix_heads[neighbor] = carried
                    suffix_predecessors[neighbor] = current
                    queue.push(neighbor)
        if goal is None and queue.count:
            reasons.add("search-visit-budget-exhausted")
            candidate["details"]["reason"] = "search-visit-budget-exhausted"
        queue.clear()
        if goal is None:
            # Other prefixes might free a suffix. Never claim their absence.
            reasons.add("route-prefix-enumeration-incomplete")
            continue
        suffix = _chain(suffix_predecessors, goal)
        if suffix is None or len(prefix) + len(suffix) - 1 > MAX_PATH_STEPS:
            reasons.add("path-step-budget-exhausted")
            continue
        path = _path(
            volume,
            prefix + suffix[1:],
            sources[prefix[0]],
            {"x": x, "y": bed_y, "z": z},
            f"route-{len(paths) + 1:04d}",
        )
        replay_path(volume, path)
        paths.append(path)
        candidate["values"]["routeObserved"] = True
        candidate["details"] = {
            "reason": "geometric-route-observed",
            "pathId": path["id"],
        }
    missing = sum(column is None for column in volume.columns)
    if missing:
        reasons.add("unobserved-columns")
    if edges:
        reasons.add("unobserved-search-edges")
    if ambiguous or statuses["uncertain"]:
        reasons.add("ambiguous-collision-or-mapped-policy")
    incomplete = bool(reasons)
    outcome = (
        "empty-candidates"
        if not candidates and not incomplete
        else "routes-observed"
        if paths
        else "incomplete-search"
        if incomplete
        else "no-route-observed-within-bounds"
    )
    b = volume.metadata["blockBounds"]
    denominator = (b["maxXExclusive"] - b["minX"]) * (b["maxZExclusive"] - b["minZ"])
    return {
        "policyVersion": POLICY_VERSION,
        "status": "incomplete" if incomplete else "complete",
        "outcome": outcome,
        "counts": {
            "denominator": denominator,
            "valid": len(candidates),
            "excluded": denominator - len(candidates),
            "interiorColumns": interior_count,
            "haloColumns": sum(column is not None for column in volume.columns)
            - interior_count,
            "missingColumns": missing,
            "mappedBeds": len(candidates),
            "bedStatuses": statuses,
            "surfaceSources": sum(
                _inside(b, source["x"], source["z"]) for source in sources.values()
            ),
            "sourceReachableBeds": reachable_beds,
            "routes": len(paths),
        },
        "search": {
            "observedSurfaceSources": len(sources),
            "haloSurfaceSources": sum(
                not _inside(b, source["x"], source["z"]) for source in sources.values()
            ),
            "visits": visits,
            "maxVisits": max_visits,
            "maxPaths": max_paths,
            "maxPathSteps": MAX_PATH_STEPS,
            "incompleteReasons": sorted(reasons),
            "unobservedEdgeEncounters": edges,
            "unobservedEdgeExamples": edge_examples,
            "ambiguousEncounters": ambiguous,
        },
        "columns": candidates,
        "pathReplay": {"checked": len(paths), "valid": len(paths)},
        "findings": [
            {
                "kind": "geometric-cave-paths",
                "outcome": outcome,
                "routes": len(paths),
                "globalContainment": "not-established",
            }
        ],
        "interpretation": "Face-adjacent geometry with conservative collision and carried-head constraints. Connectivity establishes neither actual flow nor the generation phase. Bounded observations never certify global containment.",
    }, paths
