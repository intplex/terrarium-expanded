"""Verified single operations for verification."""

from __future__ import annotations

from typing import Any


def build_request(prepared, probes, halo_chunks, fluid_ticks, selected, identifier):
    """Validate every selected capture budget and freeze the server request."""
    for spec in selected:
        if prepared["cost"]["scoredColumns"] > spec.max_columns:
            raise ValueError(
                f"Selection exceeds {spec.id} column budget ({spec.max_columns})"
            )
    cave_budget = None
    if "caves" in probes:
        from visualtest.verification.caves.policy import preflight

        cave_budget = preflight(
            prepared["blockBounds"],
            halo_chunks,
            prepared["settings"]["min_y"],
            prepared["settings"]["min_y"] + prepared["settings"]["height"],
        )
    aquifer_budget = None
    if "aquifers" in probes:
        from visualtest.verification.aquifer.policy import preflight

        aquifer_budget = preflight(
            prepared["blockBounds"],
            prepared["settings"]["min_y"],
            prepared["settings"]["min_y"] + prepared["settings"]["height"],
        )
    vegetation_budget = None
    if "vegetation" in probes:
        from visualtest.verification.vegetation.policy import preflight

        vegetation_budget = preflight(
            prepared["blockBounds"],
            prepared["settings"]["min_y"],
            prepared["settings"]["min_y"] + prepared["settings"]["height"],
        )
    water_budget = None
    if "water-placement" in probes:
        from visualtest.verification.water.policy import preflight

        water_budget = preflight(
            prepared["blockBounds"],
            prepared["settings"]["min_y"],
            prepared["settings"]["min_y"] + prepared["settings"]["height"],
        )
    fluid_budget = None
    if "fluid-updates" in probes:
        from visualtest.verification.fluids.policy import preflight

        fluid_budget = preflight(
            prepared["blockBounds"],
            prepared["settings"]["min_y"],
            prepared["settings"]["min_y"] + prepared["settings"]["height"],
            halo_chunks=halo_chunks,
        )
    request: dict[str, Any] = dict(
        schemaVersion=1,
        kind="minecraft-verification-request",
        id=identifier,
        blockBounds=prepared["blockBounds"],
        haloChunks=halo_chunks,
        probes=list(probes),
        fluidTicks=fluid_ticks,
        runtimeConfiguration=[
            dict(path=item["path"], destination=item["path"], sha256=item["sha256"])
            for item in prepared.get("runtimeInputs", [])
            if item["path"].startswith("config/")
        ],
    )
    if any(spec.test_only for spec in selected):
        request["testOnly"] = True
    if cave_budget is not None:
        request["caves"] = cave_budget
    if aquifer_budget is not None:
        request["aquifers"] = aquifer_budget
    if vegetation_budget is not None:
        request["vegetation"] = vegetation_budget
    if water_budget is not None:
        request["waterPlacement"] = water_budget
    if fluid_budget is not None:
        request["fluidUpdates"] = fluid_budget
    if "structures" in probes:
        request["structures"] = {
            "generateStructures": prepared["settings"]["generate_structures"],
            "villages": prepared["settings"]["generation"]["villages"],
        }
    cost: dict[str, Any] = dict(
        prepared["cost"],
        expectedWorldCount=1,
        tickBudget=fluid_ticks,
        additionalGeneration="Minecraft also generates spawn and dependency chunks; scored columns exclude halo.",
    )
    if cave_budget is not None:
        cost["caves"] = cave_budget
    if vegetation_budget is not None:
        cost["vegetation"] = vegetation_budget
    if water_budget is not None:
        cost["waterPlacement"] = water_budget
    if fluid_budget is not None:
        cost["fluidUpdates"] = fluid_budget
        cost["additionalSimulationSecondsAt20Tps"] = fluid_ticks / 20
    return request, cost
