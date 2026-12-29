"""Validate regional owner metadata and only selected numeric payloads."""

from __future__ import annotations

from visualtest.previews.bundle import (
    BASE_FIELDS,
    entry,
    read_json,
    tile_grid,
    verify_reference,
    worker,
)

from .metadata import intersects
from .regional_inputs import verify_fields, verify_profile, verify_source_evidence
from .regional_plan import read_owners, read_plan, verify_coverage


def _regional(root, index, selection):
    """Validate all owners, then verify numeric receipts only in the selection."""
    plan, grid, scenario, planned, references = read_plan(root, index)
    owners = read_owners(plan, grid, planned)
    seen, attempts, fields, selected_settings = set(), set(), {}, None
    shared_identity, shared_settings, source_versions = None, None, {}
    valid, completed = 0, 0
    for reference in references:
        identifier = reference.get("id") if isinstance(reference, dict) else None
        if identifier not in owners or identifier in seen:
            raise ValueError("Unknown or duplicate completed regional tile")
        seen.add(identifier)
        owner = owners[identifier]
        request_path = verify_reference(root, reference.get("request"))
        worker_path = verify_reference(root, reference.get("workerResult"))
        attempt_root = request_path.parent
        if (
            request_path.name != "request.json"
            or worker_path != attempt_root / "worker-result.json"
            or attempt_root in attempts
        ):
            raise ValueError("Regional attempt references alias or disagree")
        attempts.add(attempt_root)
        request, result = read_json(request_path), read_json(worker_path)
        if request.get("generationMode") != plan.get("generationMode"):
            raise ValueError(
                "Regional request generation mode differs from frozen plan"
            )
        if any(
            request.get(key) != plan.get(key)
            for key in ("samplePercent", "samplingSeed")
        ):
            raise ValueError(
                "Regional request block selection differs from frozen plan"
            )
        entry(request, "preview-request")
        entry(result, "preview-worker-result")
        for key, expected in (
            ("globalGrid", plan["globalGrid"]),
            ("sampleWindow", owner["sampleWindow"]),
            ("blockBounds", owner["bounds"]),
            ("blocksPerPixel", grid["blocksPerPixel"]),
            ("scenarioSha256", plan["scenario"]["sha256"]),
            ("layers", plan.get("layers")),
            ("codeIdentity", plan.get("codeIdentity")),
            ("sourceProvenance", False),
        ):
            if request.get(key) != expected:
                raise ValueError(f"Regional tile request differs from frozen {key}")
        receipt = read_json(verify_reference(attempt_root, result.get("tile")))
        entry(receipt, "preview-tile")
        tile_grid(receipt)
        if (
            result.get("status") != "complete"
            or receipt.get("status") != "complete"
            or result.get("id") != request.get("id")
        ):
            raise ValueError(
                "Regional worker or tile is not a matching completed result"
            )
        if (
            receipt.get("sampleWindow") != owner["sampleWindow"]
            or receipt.get("globalGrid") != plan["globalGrid"]
            or receipt.get("blockBounds") != owner["bounds"]
        ):
            raise ValueError("Regional receipt differs from its owner")
        statistics = receipt.get("statistics", {})
        window = owner["sampleWindow"]
        count = (window["maxColumnExclusive"] - window["minColumn"]) * (
            window["maxRowExclusive"] - window["minRow"]
        )
        if (
            statistics.get("plannedSamples") != count
            or type(statistics.get("validSamples")) is not int
            or not 0 <= statistics["validSamples"] <= count
        ):
            raise ValueError("Regional receipt sample counts differ from its owner")
        valid += statistics["validSamples"]
        completed += count
        verify_fields(receipt, count, fields)
        shared_settings, shared_identity, inventory = verify_profile(
            attempt_root,
            result,
            request,
            plan,
            scenario,
            shared_settings,
            shared_identity,
        )
        verify_source_evidence(
            attempt_root, receipt, request, inventory, source_versions
        )
        owner.update(
            receipt=receipt, attemptRoot=attempt_root, reference=result["tile"]
        )
        # Owner boundaries can bisect a coarse cell: select its retained cell
        # window, including the part outside the owner's physical rectangle.
        cell_bounds = dict(
            minX=grid["anchorX"] + window["minColumn"] * grid["blocksPerPixel"],
            minZ=grid["anchorZ"] + window["minRow"] * grid["blocksPerPixel"],
            maxXExclusive=min(
                grid["blockBounds"]["maxXExclusive"],
                grid["anchorX"] + window["maxColumnExclusive"] * grid["blocksPerPixel"],
            ),
            maxZExclusive=min(
                grid["blockBounds"]["maxZExclusive"],
                grid["anchorZ"] + window["maxRowExclusive"] * grid["blocksPerPixel"],
            ),
        )
        if selection is None or intersects(cell_bounds, selection):
            _, tile = worker.verify_worker_result(attempt_root, request)
            if selected_settings is not None and selected_settings != tile.settings:
                raise ValueError(
                    "Selected regional tiles have different effective settings"
                )
            selected_settings = tile.settings
            owner["tile"] = tile
    verify_coverage(index, owners, grid, seen, valid, completed)
    # An entirely pending region still exposes the required fields as unavailable.
    for name in BASE_FIELDS:
        fields.setdefault(
            name,
            {
                "units": "block-y"
                if name.endswith("Y")
                else "enum"
                if name == "waterBodyKind"
                else "boolean"
            },
        )
    return grid, owners, fields, plan
