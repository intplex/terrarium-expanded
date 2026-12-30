"""Shared mapped-water eligibility and observed state interpretation."""

from __future__ import annotations

from visualtest.previews.bundle import (
    integer,
)


def _boolean(value, label):
    if type(value) is not bool:
        raise ValueError(f"Water {label} must be an explicit boolean")


def _state(run):
    from visualtest.verification.fluids.reader import _state as fluid_state

    fluid_state(run)
    for key in ("air", "ice"):
        _boolean(run.get(key), key)
    for key in ("upperFaceFull", "collisionFull"):
        if key not in run:
            raise ValueError("Water intervals require explicit nullable support fields")
        if run.get(key) is not None:
            _boolean(run[key], key)
    if not isinstance(run.get("state"), str) or len(run["state"]) > 4096:
        raise ValueError("Water intervals require bounded block state strings")
    if run["air"] and (
        run["fluidId"] is not None
        or run["ice"]
        or run["collisionFull"]
        or run["upperFaceFull"]
    ):
        raise ValueError("Water interval has inconsistent air state")
    if run["ice"] and run["fluidId"] is not None:
        raise ValueError("Ice interval contains a fluid")


def _at(runs, y):
    return next((run for run in runs if run["minY"] <= y < run["maxYExclusive"]), None)


def _band(model, document):
    """Check the interval already selected by the shared Java production policy."""
    lo, hi = model.get("candidateMinY"), model.get("candidateMaxYExclusive")
    if (
        "candidateMinY" not in model
        or "candidateMaxYExclusive" not in model
        or model.get("candidatePolicy") != "mapped-water-band-v1"
    ):
        raise ValueError(
            "Water model requires its shared candidate policy and explicit endpoints"
        )
    if lo is None and hi is None:
        bed, head = model.get("effectiveSolidTopY"), model.get("mappedWaterSurfaceY")
        if (
            bed is not None
            and head is not None
            and max(document["minY"], bed + 1)
            < min(document["maxYExclusive"], head + 1)
        ):
            raise ValueError("Water model omitted an eligible candidate band")
        return None
    integer(lo, "candidate minimum Y", document["minY"], document["maxYExclusive"] - 1)
    integer(hi, "candidate maximum Y", lo + 1, document["maxYExclusive"])
    bed, head = model.get("effectiveSolidTopY"), model.get("mappedWaterSurfaceY")
    if (
        bed is None
        or head is None
        or lo != max(document["minY"], bed + 1)
        or hi != min(document["maxYExclusive"], head + 1)
    ):
        raise ValueError(
            "Candidate band contradicts mapped bed/head or dimension clipping"
        )
    return lo, hi
