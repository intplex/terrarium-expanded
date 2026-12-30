"""Measure mapped-band agreement without inventing missing observations."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from .model import _at, _band
from .policy import INTERPRETATION, MODEL_FIELDS
from .reader import decode_observation


def _category(run):
    if run["fluidId"] in ("minecraft:water", "minecraft:flowing_water"):
        if run["waterlogged"]:
            return "waterloggedCells"
        return (
            "plainWaterCells"
            if run["blockId"] == "minecraft:water"
            else "embeddedWaterCells"
        )
    if run["ice"]:
        return "iceCells"
    return "otherFluidCells" if run["fluidId"] is not None else "absentCells"


def analyze_observation(document, *, preview_samples=None) -> dict[str, Any]:
    decode_observation(document)
    preview_samples = preview_samples or {}
    indexed = {(column["x"], column["z"]): column for column in document["columns"]}
    b, rows = document["blockBounds"], []
    measures = (
        "expectedWetCells",
        "observedCandidateCells",
        "unobservedCandidateCells",
        "plainWaterCells",
        "sourceWaterCells",
        "flowingWaterCells",
        "waterloggedCells",
        "embeddedWaterCells",
        "iceCells",
        "otherFluidCells",
        "absentCells",
        "absentPlainWaterCells",
        "belowBandWaterCells",
        "aboveBandWaterCells",
        "waterWithoutCandidateCells",
    )
    counts: dict[str, int] = dict.fromkeys(measures, 0)
    counts.update(
        plannedColumns=document["columnCount"],
        measuredColumns=len(indexed),
        missingColumns=document["columnCount"] - len(indexed),
        eligibleColumns=0,
        noCandidateColumns=0,
        unknownModelColumns=0,
        completeBandColumns=0,
        matchedPreviewSamples=0,
        comparablePreviewSamples=0,
        changedPreviewSamples=0,
        applicableWaterTopPairs=0,
    )
    for z in range(b["minZ"], b["maxZExclusive"]):
        for x in range(b["minX"], b["maxXExclusive"]):
            column = indexed.get((x, z))
            row: dict[str, Any] = dict.fromkeys(measures, 0)
            row.update(
                x=x,
                z=z,
                agreement="unobserved",
                candidateMinY=None,
                candidateMaxYExclusive=None,
                expectedWetCells=None,
                unobservedCandidateCells=None,
                actualWaterTopY=None,
                contiguousWaterBottomY=None,
                observedFloorY=None,
                waterTopDelta=None,
                bedSupport="unknown",
                preview=None,
            )
            rows.append(row)
            if column is None:
                continue
            model, runs = column["mapped"], column["intervals"]
            row.update(
                mapped=deepcopy(model),
                observed=deepcopy(column["observed"]),
                mappedBed=deepcopy(column.get("mappedBed")),
                belowMappedBed=deepcopy(column.get("belowMappedBed")),
            )
            row["observedYCells"] = sum(
                run["maxYExclusive"] - run["minY"] for run in runs
            )
            row["unobservedYCells"] = (
                document["maxYExclusive"] - document["minY"] - row["observedYCells"]
            )
            bed = column.get("mappedBed")
            if bed is not None and bed["upperFaceFull"] is not None:
                row["bedSupport"] = (
                    "upper-face-full"
                    if bed["upperFaceFull"]
                    else "open-or-partial-face"
                )
            water = [run for run in runs if _category(run) == "plainWaterCells"]
            if water:
                row["actualWaterTopY"] = water[-1]["maxYExclusive"] - 1
                bottom = water[-1]["minY"]
                for run in reversed(water[:-1]):
                    if run["maxYExclusive"] != bottom:
                        break
                    bottom = run["minY"]
                row["contiguousWaterBottomY"] = bottom
                floor = _at(runs, bottom - 1)
                if floor and floor["collisionFull"]:
                    row["observedFloorY"] = bottom - 1
            band = _band(model, document) if model else None
            if (
                model is None
                or not model["waterDataComplete"]
                or model["effectiveSolidTopY"] is None
            ):
                counts["unknownModelColumns"] += 1
                row["agreement"] = "unknown-model-support"
                if column.get("modelReferenceError"):
                    row["modelReferenceError"] = column["modelReferenceError"]
            elif band is None:
                counts["noCandidateColumns"] += 1
                row["agreement"] = "no-candidate"
                row["waterWithoutCandidateCells"] = sum(
                    run["maxYExclusive"] - run["minY"] for run in water
                )
            else:
                lo, hi = band
                counts["eligibleColumns"] += 1
                row.update(
                    candidateMinY=lo,
                    candidateMaxYExclusive=hi,
                    expectedWetCells=hi - lo,
                )
                for run in runs:
                    length = max(
                        0, min(hi, run["maxYExclusive"]) - max(lo, run["minY"])
                    )
                    row["observedCandidateCells"] += length
                    category = _category(run)
                    row[category] += length
                    if category == "plainWaterCells":
                        row[
                            "sourceWaterCells" if run["source"] else "flowingWaterCells"
                        ] += length
                        row["belowBandWaterCells"] += max(
                            0, min(lo, run["maxYExclusive"]) - run["minY"]
                        )
                        row["aboveBandWaterCells"] += max(
                            0, run["maxYExclusive"] - max(hi, run["minY"])
                        )
                row["unobservedCandidateCells"] = (
                    hi - lo - row["observedCandidateCells"]
                )
                row["absentPlainWaterCells"] = (
                    row["observedCandidateCells"] - row["plainWaterCells"]
                )
                counts["completeBandColumns"] += int(
                    not row["unobservedCandidateCells"]
                )
                row["agreement"] = (
                    "unobserved"
                    if row["unobservedCandidateCells"]
                    else "other-fluid"
                    if row["otherFluidCells"]
                    else "ice-covered"
                    if row["iceCells"]
                    else "waterlogged"
                    if row["waterloggedCells"]
                    else "embedded-water"
                    if row["embeddedWaterCells"]
                    else "missing-water"
                    if row["absentCells"]
                    else "flowing-water"
                    if row["flowingWaterCells"]
                    else "open-water"
                )
                if row["actualWaterTopY"] is not None and not row["unobservedYCells"]:
                    row["waterTopDelta"] = (
                        row["actualWaterTopY"] - model["mappedWaterSurfaceY"]
                    )
                    counts["applicableWaterTopPairs"] += 1
            for name in measures:
                counts[name] += row[name] or 0
            preview = preview_samples.get((x, z))
            if preview is not None:
                counts["matchedPreviewSamples"] += 1
                row["preview"] = deepcopy(preview)
                values, validity = (
                    preview.get("fields", {}),
                    preview.get("validity", {}),
                )
                differences = {
                    key: dict(preview=values[key], model=model[key])
                    for key in MODEL_FIELDS
                    if model
                    and key in values
                    and validity.get(key) in ("valid", "inapplicable")
                    and values[key] != model.get(key)
                }
                row["preview"]["differences"] = differences
                comparable = bool(model) and any(
                    validity.get(key) == "valid" for key in MODEL_FIELDS
                )
                counts["comparablePreviewSamples"] += int(comparable)
                counts["changedPreviewSamples"] += int(bool(differences))
    discrepancies = sorted(
        (row for row in rows if row["waterTopDelta"] is not None),
        key=lambda row: (-abs(row["waterTopDelta"]), row["z"], row["x"]),
    )[:16]
    discrepancies = [
        {
            key: row[key]
            for key in (
                "x",
                "z",
                "agreement",
                "waterTopDelta",
                "actualWaterTopY",
                "candidateMinY",
                "candidateMaxYExclusive",
                "expectedWetCells",
                "plainWaterCells",
                "absentCells",
                "bedSupport",
            )
        }
        for row in discrepancies
    ]
    return dict(
        status="partial"
        if counts["missingColumns"]
        or any(row.get("unobservedYCells", 0) for row in rows)
        else "complete",
        counts=counts,
        columns=rows,
        topDiscrepancies=deepcopy(discrepancies),
        interpretation=INTERPRETATION,
    )
