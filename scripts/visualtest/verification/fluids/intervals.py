"""Compare exact fluid endpoints with coverage and transition accounting."""

from __future__ import annotations

from typing import Any

from .policy import INTERPRETATION, POLICY_VERSION, TRANSITION_SEMANTICS, TRANSITIONS
from .reader import _family, _state, _validate_pair


def _spans(a, b):
    """Join overlapping observed ranges; an interval gap never means dry."""
    i = j = 0
    while i < len(a) and j < len(b):
        left, right = a[i], b[j]
        lo, hi = (
            max(left["minY"], right["minY"]),
            min(left["maxYExclusive"], right["maxYExclusive"]),
        )
        if lo < hi:
            yield lo, hi, _state(left), _state(right)
        if left["maxYExclusive"] <= right["maxYExclusive"]:
            i += 1
        else:
            j += 1


def _mapped_band(column, y):
    if not column["waterDataComplete"]:
        return None
    head = column.get("mappedWaterSurfaceY")
    if head is None:
        return False
    bed = column.get("effectiveSolidTopY")
    return None if bed is None else bed < y <= head


def _changes(a, b, before, after, y):
    wet_a, wet_b = a["fluidId"] is not None, b["fluidId"] is not None
    mapped_a, mapped_b = _mapped_band(before, y), _mapped_band(after, y)
    same_band = all(
        before.get(k) == after.get(k)
        for k in ("mappedWaterSurfaceY", "effectiveSolidTopY", "waterDataComplete")
    )
    flags = dict(
        changed=True,
        newlyWet=not wet_a and wet_b,
        newlyDry=wet_a and not wet_b,
        flowToSource=wet_a
        and wet_b
        and not a["source"]
        and b["source"]
        and _family(a["fluidId"]) == _family(b["fluidId"]),
        sourceToFlow=wet_a
        and wet_b
        and a["source"]
        and not b["source"]
        and _family(a["fluidId"]) == _family(b["fluidId"]),
        amountChanged=wet_a and wet_b and a["amount"] != b["amount"],
        fluidReplacement=wet_a
        and wet_b
        and _family(a["fluidId"]) != _family(b["fluidId"]),
        fluidIdChanged=wet_a and wet_b and a["fluidId"] != b["fluidId"],
        waterlogged=not a["waterlogged"] and b["waterlogged"],
        noLongerWaterlogged=a["waterlogged"] and not b["waterlogged"],
        fallingChanged=a["falling"] != b["falling"],
        blockChanged=a["blockId"] != b["blockId"],
        outsideMappedBand=(wet_a or wet_b)
        and same_band
        and mapped_a is False
        and mapped_b is False,
        mappedBandUnknown=(wet_a or wet_b)
        and (not same_band or mapped_a is None or mapped_b is None),
    )
    return [name for name in TRANSITIONS if flags[name]]


def compare_observations(
    initial, final, *, requested_ticks, coverage
) -> dict[str, Any]:
    chunks = _validate_pair(initial, final, requested_ticks, coverage)
    before = {(c["x"], c["z"]): c for c in initial["columns"]}
    after = {(c["x"], c["z"]): c for c in final["columns"]}
    totals, unresolved = ({name: 0 for name in TRANSITIONS} for _ in range(2))
    paired = resolved = changed = 0
    records, columns = [], []
    bounds = initial["blockBounds"]
    for z in range(bounds["minZ"], bounds["maxZExclusive"]):
        for x in range(bounds["minX"], bounds["maxXExclusive"]):
            a, b = before.get((x, z)), after.get((x, z))
            eligible = chunks[(x // 16, z // 16)]["complete"]
            observed, delta, count = 0, 0, 0
            if a is not None and b is not None:
                for lo, hi, old, new in _spans(a["intervals"], b["intervals"]):
                    length = hi - lo
                    paired += length
                    observed += length
                    if eligible:
                        resolved += length
                    delta += length * (
                        int(new["fluidId"] is not None)
                        - int(old["fluidId"] is not None)
                    )
                    if old == new:
                        continue
                    changed += length
                    count += length
                    for y in range(lo, hi):
                        changes = _changes(old, new, a, b, y)
                        destination = totals if eligible else unresolved
                        for name in changes:
                            destination[name] += 1
                        records.append(
                            dict(
                                x=x,
                                y=y,
                                z=z,
                                before=old,
                                after=new,
                                transitions=changes,
                                coverage="complete" if eligible else "unresolved",
                            )
                        )
            full_column = observed == initial["maxYExclusive"] - initial["minY"]
            columns.append(
                dict(
                    x=x,
                    z=z,
                    pairedVoxels=observed,
                    changedVoxels=count,
                    complete=eligible and full_column,
                    wetCellDelta=delta if eligible and full_column else None,
                    observedWetCellDelta=delta,
                )
            )
    return dict(
        schemaVersion=1,
        kind="fluid-update-comparison",
        policyVersion=POLICY_VERSION,
        status="complete"
        if resolved == initial["voxelCount"]
        and all(c["complete"] for c in chunks.values())
        else "partial",
        interpretation=INTERPRETATION,
        blockBounds=bounds,
        minY=initial["minY"],
        maxYExclusive=initial["maxYExclusive"],
        requestedTickDelta=requested_ticks,
        actualTickDelta=final["tick"] - initial["tick"],
        initialTick=initial["tick"],
        finalTick=final["tick"],
        initialGameTime=initial["gameTime"],
        finalGameTime=final["gameTime"],
        coverage=dict(
            plannedVoxels=initial["voxelCount"],
            pairedEndpointVoxels=paired,
            resolvedVoxels=resolved,
            unresolvedVoxels=initial["voxelCount"] - resolved,
            unobservedVoxels=initial["voxelCount"] - paired,
            completeChunks=sum(c["complete"] for c in chunks.values()),
            requestedChunks=len(chunks),
            chunks=list(chunks.values()),
        ),
        transitions=totals,
        unresolvedTransitions=unresolved,
        transitionSemantics=TRANSITION_SEMANTICS,
        counts=dict(
            changedEndpointVoxels=changed,
            unchangedEndpointVoxels=paired - changed,
            resolvedChangedVoxels=totals["changed"],
            unresolvedChangedVoxels=unresolved["changed"],
        ),
        columns=columns,
        changes=records,
    )
