"""Explicit Minecraft verification orchestration and retained lifecycle evidence.

Scientific probes register here when implemented. Unavailable measurements
reject before world creation. The injectable registry is also the boundary
used by synthetic lifecycle tests."""

from __future__ import annotations

from visualtest.verification.runtime.policy import select_probes
from visualtest.verification.runtime.single import _execute_single


def execute_verification(
    project,
    source,
    output,
    bounds,
    *,
    probes,
    halo_chunks=2,
    fluid_ticks=0,
    eula,
    launch,
    registry=None,
):
    """Keep ordinary verification single-world; aquifers explicitly opts into a pair."""
    select_probes(probes, registry=registry, fluid_ticks=fluid_ticks)
    if "aquifers" in probes:
        from visualtest.verification.paired import execute_pair

        return execute_pair(
            project,
            source,
            output,
            bounds,
            probes=probes,
            halo_chunks=halo_chunks,
            fluid_ticks=fluid_ticks,
            eula=eula,
            launch=launch,
            registry=registry,
        )
    return _execute_single(
        project,
        source,
        output,
        bounds,
        probes=probes,
        halo_chunks=halo_chunks,
        fluid_ticks=fluid_ticks,
        eula=eula,
        launch=launch,
        registry=registry,
    )
