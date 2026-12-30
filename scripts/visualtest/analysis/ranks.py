"""Deterministic, bounded investigation leads over retained numeric samples.

These selectors describe a model or an aligned model change. They do not assert
the presence of a physical cliff, drainage, placed water or a geographic error.
"""

from __future__ import annotations

import hashlib
import json
from collections import deque
from itertools import chain
from typing import Any

from visualtest.previews.bundle import REGISTRY_ID

MAX_RANK_SAMPLES = 262_144
MINIMUM_HEIGHT_STEP = 4
PREVIEW_RANKS = ("height-step", "water-plateau", "ocean-boundary")
CHANGE_RANKS = (
    "bed-shift",
    "ocean-flip",
    "water-gain",
    "water-loss",
    "biome-transition",
)
RANKS = PREVIEW_RANKS + CHANGE_RANKS
REQUIRED_FIELDS = {
    "height-step": ("effectiveSolidTopY",),
    "water-plateau": ("mappedWaterSurfaceY",),
    "ocean-boundary": ("oceanMask",),
    "bed-shift": ("effectiveSolidTopY",),
    "ocean-flip": ("oceanMask",),
    "water-gain": ("waterPresence",),
    "water-loss": ("waterPresence",),
    "biome-transition": ("biomeId",),
}


def _window(grid, requested):
    bounds, spacing = grid["blockBounds"], grid["blocksPerPixel"]
    requested = bounds if requested is None else requested
    x0, z0 = (
        max(bounds["minX"], requested["minX"]),
        max(bounds["minZ"], requested["minZ"]),
    )
    x1, z1 = (
        min(bounds["maxXExclusive"], requested["maxXExclusive"]),
        min(bounds["maxZExclusive"], requested["maxZExclusive"]),
    )
    if x1 <= x0 or z1 <= z0:
        return 0
    return (
        (x1 - bounds["minX"] + spacing - 1) // spacing
        - (x0 - bounds["minX"]) // spacing
    ) * (
        (z1 - bounds["minZ"] + spacing - 1) // spacing
        - (z0 - bounds["minZ"]) // spacing
    )


def _value(cell, field):
    if cell.get("validity", {}).get(field) == "valid":
        return cell.get("fields", {}).get(field)
    return None


def _transition(value):
    if isinstance(value, dict) and set(value) >= {"before", "after"}:
        return value["before"], value["after"]
    if isinstance(value, str) and " → " in value:
        return tuple(value.split(" → ", 1))
    return None


def _ocean(value):
    if value in (1, "ocean", "OCEAN", True):
        return True
    if value in (0, "land", "LAND", False):
        return False
    return None


def _node(cell, score, group=None, detail=None):
    return dict(cell=cell, score=score, group=group, detail=detail)


def _add(nodes, key, cell, score, detail):
    current = nodes.get(key)
    if current is None or score > current["score"]:
        nodes[key] = _node(cell, score, detail=detail)


def _components(nodes):
    remaining = set(nodes)
    # Seed selection is independent of dict insertion order and tile partition.
    for seed in sorted(nodes):
        if seed not in remaining:
            continue
        remaining.remove(seed)
        queue, group = deque([seed]), []
        while queue:
            row, column = key = queue.popleft()
            group.append(key)
            for neighbour in (
                (row - 1, column),
                (row, column - 1),
                (row, column + 1),
                (row + 1, column),
            ):
                if neighbour in remaining and (
                    nodes[neighbour]["group"] == nodes[seed]["group"]
                ):
                    remaining.remove(neighbour)
                    queue.append(neighbour)
        yield sorted(group)


def _region(name, keys, nodes, spacing, denominator, pairs) -> dict[str, Any]:
    cells = [nodes[key]["cell"] for key in keys]
    peak_key = min(keys, key=lambda key: (-nodes[key]["score"], *key))
    peak = nodes[peak_key]
    size_scored = name in (
        "water-plateau",
        "ocean-boundary",
        "ocean-flip",
        "water-gain",
        "water-loss",
        "biome-transition",
    )
    score = len(keys) if size_scored else peak["score"]
    units = "samples" if size_scored else "block Y"
    bounds = [cell["cell"]["blockBounds"] for cell in cells]
    fingerprint = hashlib.sha256(
        json.dumps([name, keys], separators=(",", ":")).encode("utf-8")
    ).hexdigest()[:20]
    evidence = []
    for cell in chain((peak["cell"],), cells):
        for reference in cell.get("evidence", []):
            if reference not in evidence:
                evidence.append(reference)
            if len(evidence) >= 16:
                break
        if len(evidence) >= 16:
            break
    descriptions = {
        "height-step": "Adjacent retained effective-bed samples differ by at least the selected step. This is a model lead; it is not a physical cliff observation.",
        "water-plateau": "Connected retained mapped water candidates have one equal block elevation. These are candidate heads, not observed placed fluids.",
        "ocean-boundary": "Observed neighbouring retained ocean classifications differ. Missing neighbours do not create boundaries.",
        "bed-shift": "Connected retained effective-bed samples changed; signed deltas are after minus before.",
        "ocean-flip": "Connected retained ocean classifications changed in the recorded direction.",
        "water-gain": "The aligned model changed from dry to eligible mapped water. This does not establish placed water gain.",
        "water-loss": "The aligned model changed from eligible mapped water to dry. This does not establish a drained lake.",
        "biome-transition": "Connected surface biome source samples changed in the recorded direction. This is not an underground or generated biome observation.",
    }
    observations: dict[str, Any] = dict(
        description=descriptions[name], peak=peak["detail"]
    )
    if name == "height-step":
        observations["minimumStepBlockY"] = MINIMUM_HEIGHT_STEP
    if name == "bed-shift":
        values = [nodes[key]["score"] for key in keys]
        observations["maximumAbsoluteDeltaBlockY"] = max(values)
    return dict(
        id=f"{name}-{fingerprint}",
        rankKind=name,
        sampled=dict(peak["cell"]["sampled"]),
        blockBounds=dict(
            minX=min(item["minX"] for item in bounds),
            minZ=min(item["minZ"] for item in bounds),
            maxXExclusive=max(item["maxXExclusive"] for item in bounds),
            maxZExclusive=max(item["maxZExclusive"] for item in bounds),
        ),
        score=score,
        units=units,
        sampleCount=len(keys),
        blocksPerPixel=spacing,
        **(
            {"denominatorPairs": denominator}
            if pairs
            else {"denominatorSamples": denominator}
        ),
        observations=observations,
        evidence=evidence,
    )


def rank_source(source, name, bounds=None):
    """Find four-connected leads, with an explicit finite scan budget.

    ``bounds`` selects cells intersecting a half-open block rectangle. Neighbour
    comparisons remain inside this selection. Missing cells break connectivity.
    The caller paginates the stable region ordering and caps returned records.
    """
    if name not in RANKS:
        raise ValueError(f"Unknown rank: {name}; choose from {', '.join(RANKS)}")
    comparison = source.index.get("kind") == "preview-comparison"
    if comparison != (name in CHANGE_RANKS):
        raise ValueError(
            f"Rank {name} requires a {'comparison' if name in CHANGE_RANKS else 'preview'} bundle"
        )
    planned = _window(source.grid, bounds)
    if planned > MAX_RANK_SAMPLES:
        raise ValueError(
            f"Rank selection has {planned} cells; limit is {MAX_RANK_SAMPLES}. Select smaller --block-bounds."
        )
    required = REQUIRED_FIELDS[name]
    missing = [field for field in required if field not in source.fields]
    nodes, previous, current = {}, {}, {}
    scanned = eligible = eligible_pairs = 0
    current_row = None
    pair_rank = name in ("height-step", "ocean-boundary")
    field = required[0]
    for cell in source.iter_cells(bounds=bounds, fields=required):
        scanned += 1
        if scanned > MAX_RANK_SAMPLES:
            raise ValueError("Rank input exceeded the finite scan budget")
        row, column = cell["cell"]["row"], cell["cell"]["column"]
        if current_row != row:
            previous = (
                current if current_row is not None and row == current_row + 1 else {}
            )
            current, current_row = {}, row
        value = _value(cell, field)
        if name == "ocean-boundary":
            value = _ocean(value)
        if value is None:
            continue
        eligible += 1
        key = row, column
        if pair_rank:
            for other_key, other in (
                ((row, column - 1), current.get(column - 1)),
                ((row - 1, column), previous.get(column)),
            ):
                if other is None:
                    continue
                other_cell, other_value = other
                eligible_pairs += 1
                if name == "height-step":
                    score = abs(value - other_value)
                    if score < MINIMUM_HEIGHT_STEP:
                        continue
                    distance = abs(
                        cell["sampled"]["x"] - other_cell["sampled"]["x"]
                    ) + abs(cell["sampled"]["z"] - other_cell["sampled"]["z"])
                    detail = dict(
                        before=other_cell["sampled"],
                        after=cell["sampled"],
                        signedStepBlockY=value - other_value,
                        distanceBlocks=distance,
                        absoluteStepPerBlock=score / distance if distance else None,
                    )
                else:
                    if value == other_value:
                        continue
                    score = 1
                    detail = dict(first=other_cell["sampled"], second=cell["sampled"])
                _add(nodes, key, cell, score, detail)
                _add(nodes, other_key, other_cell, score, detail)
            current[column] = cell, value
        elif name == "water-plateau":
            nodes[key] = _node(
                cell, 1, group=value, detail=dict(mappedWaterSurfaceY=value)
            )
        elif name == "bed-shift":
            if value:
                nodes[key] = _node(cell, abs(value), detail=dict(deltaBlockY=value))
        else:
            transition = _transition(value)
            if transition is None:
                raise ValueError(
                    f"Rank {name} requires decoded directional transitions"
                )
            before, after = transition
            allowed = (
                {"dry", "wet"}
                if name in ("water-gain", "water-loss")
                else {"land", "ocean"}
                if name == "ocean-flip"
                else None
            )
            if (
                allowed is not None
                and any(value not in allowed for value in transition)
            ) or (
                name == "biome-transition"
                and any(
                    not isinstance(value, str) or not REGISTRY_ID.fullmatch(value)
                    for value in transition
                )
            ):
                raise ValueError(f"Rank {name} has unsupported transition categories")
            selected = (
                (before, after) == ("dry", "wet")
                if name == "water-gain"
                else (before, after) == ("wet", "dry")
                if name == "water-loss"
                else before != after
            )
            if selected:
                nodes[key] = _node(
                    cell,
                    1,
                    group=transition,
                    detail=dict(before=before, after=after),
                )
    denominator = eligible_pairs if pair_rank else eligible
    regions = [
        _region(
            name, keys, nodes, source.grid["blocksPerPixel"], denominator, pair_rank
        )
        for keys in _components(nodes)
        if name != "water-plateau" or len(keys) >= 2
    ]
    regions.sort(
        key=lambda record: (
            -record["score"],
            record["sampled"]["z"],
            record["sampled"]["x"],
            record["id"],
        )
    )
    for rank, record in enumerate(regions, 1):
        record["rank"] = rank
    units = "samples" if name not in ("height-step", "bed-shift") else "block Y"
    values = {
        "rank.regionCount": (len(regions) if denominator else None, "regions"),
        "rank.selectedSamples": (
            sum(record["sampleCount"] for record in regions) if denominator else None,
            "samples",
        ),
        "rank.maximumScore": (
            max((record["score"] for record in regions), default=0)
            if denominator
            else None,
            units,
        ),
        "rank.eligibleSamples": (eligible, "samples"),
    }
    return dict(
        records=regions,
        metrics={
            key: dict(
                value=value, units=unit, supportSamples=denominator, minimumSamples=1
            )
            for key, (value, unit) in values.items()
        },
        coverage=dict(
            plannedSamples=planned,
            scannedSamples=scanned,
            eligibleSamples=eligible,
            missingOrInapplicableSamples=scanned - eligible,
            eligiblePairs=eligible_pairs if pair_rank else None,
            missingFields=missing,
            blocksPerPixel=source.grid["blocksPerPixel"],
            denominator="observed neighbouring sample pairs"
            if pair_rank
            else "valid and applicable retained samples",
            connectivity="four-connected retained cells across tile seams; missing samples split regions",
            scanLimitSamples=MAX_RANK_SAMPLES,
        ),
    )
