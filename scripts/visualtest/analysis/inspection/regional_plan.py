"""Validate frozen regional plans, unique sample owners and coverage totals."""

from __future__ import annotations

from visualtest.previews.bundle import entry, read_json, tile_grid, verify_reference

from .metadata import _grid


def read_plan(root, index):
    """Read the frozen sampling and resource contract before any payload selection."""
    from visualtest.surveys.plan import plan_document_digest

    entry(index, "preview-regional")
    if index.get("status") not in ("complete", "partial"):
        raise ValueError("Regional preview has no published coverage")
    plan = read_json(verify_reference(root, index.get("plan")))
    entry(plan, "preview-regional-plan")
    if plan["id"] != index["id"] or plan.get("planDigest") != plan_document_digest(
        plan
    ):
        raise ValueError("Regional preview plan identity differs")
    grid = _grid(plan.get("globalGrid"))
    for key in ("blockBounds", "grid", "globalGrid", "seed"):
        if index.get(key) != plan.get(key):
            raise ValueError(f"Regional preview index has inconsistent {key}")
    if (
        plan.get("grid") != plan.get("globalGrid")
        or plan.get("blocksPerPixel") != grid["blocksPerPixel"]
    ):
        raise ValueError("Regional plan grid differs from its sampling policy")
    if "renderOptions" in plan and index.get("renderOptions") != plan["renderOptions"]:
        raise ValueError("Regional rendering differs from the frozen plan")
    scenario_ref = plan.get("scenario")
    scenario = read_json(verify_reference(root, scenario_ref))
    if scenario.get("seed") != plan.get("seed"):
        raise ValueError("Regional scenario seed differs from the frozen plan")
    verify_reference(root, plan.get("originalScenario"))
    resources = plan.get("resources")
    if not isinstance(resources, list) or len(resources) > 4096:
        raise ValueError("Regional resources are not a bounded inventory")
    for reference in resources:
        verify_reference(root, reference)
    planned, references = plan.get("tiles"), index.get("tiles")
    if (
        not isinstance(planned, list)
        or not 1 <= len(planned) <= 4096
        or not isinstance(references, list)
        or len(references) > len(planned)
    ):
        raise ValueError("Invalid regional tile inventory")
    return plan, grid, scenario, planned, references


def read_owners(plan, grid, planned):
    """Require exactly one tile owner for every retained grid position."""
    owners, occupied = {}, bytearray(grid["width"] * grid["height"])
    for owner in planned:
        if (
            not isinstance(owner, dict)
            or not isinstance(owner.get("id"), str)
            or owner["id"] in owners
        ):
            raise ValueError("Unknown or duplicate regional tile owner")
        window = owner.get("sampleWindow")
        if not isinstance(window, dict) or any(
            type(window.get(key)) is not int
            for key in ("minColumn", "maxColumnExclusive", "minRow", "maxRowExclusive")
        ):
            raise ValueError("Regional owner has no integer sample window")
        tile_grid(
            dict(
                blockBounds=owner.get("bounds"),
                globalGrid=plan["globalGrid"],
                sampleWindow=window,
                grid=dict(
                    width=window["maxColumnExclusive"] - window["minColumn"],
                    height=window["maxRowExclusive"] - window["minRow"],
                    blocksPerPixel=grid["blocksPerPixel"],
                    anchorX=grid["anchorX"],
                    anchorZ=grid["anchorZ"],
                    sampleRule=grid["sampleRule"],
                    rowOrder=grid["rowOrder"],
                ),
            )
        )
        for row in range(window["minRow"], window["maxRowExclusive"]):
            start, stop = (
                row * grid["width"] + window["minColumn"],
                row * grid["width"] + window["maxColumnExclusive"],
            )
            if any(occupied[start:stop]):
                raise ValueError("Regional sample has multiple owners")
            occupied[start:stop] = b"\1" * (stop - start)
        owners[owner["id"]] = dict(owner, tile=None, receipt=None, attemptRoot=None)
    if not all(occupied):
        raise ValueError("Regional plan leaves samples without owners")
    return owners


def verify_coverage(index, owners, grid, seen, valid, completed):
    """Keep failed, pending and interrupted tiles separate from observed coverage."""
    outcomes, coverage = index.get("tileOutcomes"), index.get("coverage")
    if (
        not isinstance(outcomes, dict)
        or set(outcomes) != set(owners)
        or any(
            value not in ("pending", "complete", "failed", "interrupted")
            for value in outcomes.values()
        )
        or {name for name, value in outcomes.items() if value == "complete"} != seen
    ):
        raise ValueError("Regional tile outcomes differ from completed receipts")
    if index["status"] != (
        "complete" if len(seen) == len(owners) else "partial"
    ) or not isinstance(coverage, dict):
        raise ValueError("Regional index status differs from coverage")
    for key, expected in (
        ("plannedTiles", len(owners)),
        ("completeTiles", len(seen)),
        ("failedTiles", sum(v == "failed" for v in outcomes.values())),
        ("interruptedTiles", sum(v == "interrupted" for v in outcomes.values())),
        ("plannedSamples", grid["width"] * grid["height"]),
        ("completedSamples", completed),
        ("validSamples", valid),
        ("missingSamples", grid["width"] * grid["height"] - valid),
    ):
        if type(coverage.get(key)) is not int or coverage[key] != expected:
            raise ValueError(f"Regional coverage has an incorrect {key}")
    if coverage.get("complete") is not (len(seen) == len(owners)):
        raise ValueError("Regional completion flag differs from tile coverage")
