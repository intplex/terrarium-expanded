"""Command adapters for verification."""

from __future__ import annotations

import argparse

from ..runtime import paths, process
from ..runtime.errors import CommandError


def verify(args: argparse.Namespace) -> int:
    from visualtest.previews.bundle import BOUND_KEYS
    from visualtest.verification.runner import execute_verification
    from visualtest.verification.runtime.policy import select_probes

    probes = [
        name
        for name in ("water-placement", "caves", "aquifers", "vegetation", "structures")
        if getattr(args, name.replace("-", "_"))
    ]
    if args.fluid_ticks is not None:
        probes.append("fluid-updates")
        if args.fluid_ticks <= 0:
            raise CommandError("--fluid-ticks must be positive")
    select_probes(probes, fluid_ticks=args.fluid_ticks or 0)
    if args.visual_tests == "false":
        raise CommandError("Minecraft verification is disabled by --visual-tests false")
    eula = args.eula or (
        paths.PROJECT_ROOT / "eula.txt"
        if (paths.PROJECT_ROOT / "eula.txt").is_file()
        else paths.PROJECT_ROOT / "build/visual-test-config/eula.txt"
    )

    def launch(scenario, request, run_id):
        settings = {
            "regionScenario": str(scenario),
            "visualTestBackend": "server",
            "visualTestRequestedBackend": "server",
            "visualTestScreenshots": "false",
            "visualTestMapOnly": "true",
            "visualTestEulaFile": str(eula),
            "visualTestVerificationRequest": str(request),
            "visualTestRunId": run_id,
        }
        return (
            process.gradle(args, [":fabric:regionReview"], settings),
            paths.PROJECT_ROOT / "build/visual-tests" / run_id,
        )

    return execute_verification(
        paths.PROJECT_ROOT,
        args.preview,
        args.output,
        dict(zip(BOUND_KEYS, args.block_bounds)),
        probes=probes,
        halo_chunks=args.halo_chunks,
        fluid_ticks=args.fluid_ticks or 0,
        eula=eula,
        launch=launch,
    )
