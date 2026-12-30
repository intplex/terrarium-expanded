"""Command adapters for worlds."""

from __future__ import annotations

import argparse
import sys

from ..runtime import paths, process
from ..runtime.errors import CommandError


def run_world(args: argparse.Namespace) -> int:
    scenario = paths.input_path(args.scenario)
    if not scenario.is_file():
        name = (
            args.scenario
            if args.scenario.endswith(".json")
            else args.scenario + ".json"
        )
        scenario = paths.PROJECT_ROOT / "fabric/src/gametest/resources/scenarios" / name
    if not scenario.is_file():
        raise CommandError(f"Scenario not found: {args.scenario}")
    if args.failure_probes and not args.live:
        raise CommandError("--failure-probes requires --live and a disposable run.")
    if args.map_only and any(
        (args.live, args.screenshots, args.source_provenance, args.failure_probes)
    ):
        raise CommandError(
            "--map-only cannot be combined with live review, screenshots, "
            "source provenance or failure probes. Use a diagnostic run for those observations."
        )
    from visualtest.runtime.backends import resolve_backend

    resolved_backend = resolve_backend(
        args.backend, screenshots=args.screenshots, live=args.live
    )
    if args.resolved_backend is not None and args.resolved_backend != resolved_backend:
        raise CommandError(
            "Requested operations differ from the survey's pinned backend"
        )
    if resolved_backend == "client":
        raise CommandError(
            "Client GameTests are unavailable on Minecraft 1.21.1. "
            "Use the server backend without screenshots or live review."
        )
    settings = {
        "regionScenario": str(scenario),
        "visualTestBackend": resolved_backend,
        "visualTestRequestedBackend": args.backend,
        "visualTestScreenshots": str(args.screenshots).lower(),
        "visualTestEulaFile": str(
            args.eula
            or (
                paths.PROJECT_ROOT / "eula.txt"
                if (paths.PROJECT_ROOT / "eula.txt").is_file()
                else paths.PROJECT_ROOT / "build/visual-test-config/eula.txt"
            )
        ),
    }
    if args.map_only:
        settings["visualTestMapOnly"] = "true"
    if args.source_provenance:
        settings["visualTestSourceProvenance"] = "true"
    if args.structures != "scenario":
        settings["visualTestStructures"] = str(args.structures == "on").lower()
    return process.gradle(args, [":fabric:regionReview"], settings)


def capture(args: argparse.Namespace) -> int:
    return process.powershell(
        "commands/capture.ps1",
        [
            "-RunDirectory",
            str(args.run),
            "-Request",
            str(args.request),
            "-WaitSeconds",
            str(args.wait_seconds),
        ],
    )


def finish(args: argparse.Namespace) -> int:
    return process.powershell(
        "commands/finish.ps1",
        ["-RunDirectory", str(args.run), "-WaitSeconds", str(args.wait_seconds)],
    )


def analyze(args: argparse.Namespace) -> int:
    if not args.geography and any(
        value is not None
        for value in (
            args.shoreline,
            args.shoreline_buffer_meters,
            args.min_step,
            args.min_run,
        )
    ):
        raise CommandError("Shoreline and geographic thresholds require --geography.")
    command = [
        sys.executable,
        "-m",
        "visualtest.analysis.investigate",
        "--run",
        str(args.run),
        "--case",
        args.case,
        "--finding-id",
        args.finding_id,
    ]
    for name in ("compare_run", "receipt", "shoreline", "expectations"):
        value = getattr(args, name)
        if value is not None:
            command.extend(["--" + name.replace("_", "-"), str(value)])
    if args.require_conclusion:
        command.append("--require-conclusion")
    if args.geography:
        command.append("--geography")
    for name in ("shoreline_buffer_meters", "min_step", "min_run"):
        value = getattr(args, name)
        if value is not None:
            command.extend(["--" + name.replace("_", "-"), str(value)])
    return process.execute(command)


def export(args: argparse.Namespace) -> int:
    return process.powershell("commands/export.ps1", ["-RunDirectory", str(args.run)])


def status(args: argparse.Namespace) -> int:
    if args.run is not None:
        return process.powershell(
            "commands/status.ps1", ["-RunDirectory", str(args.run)]
        )
    return process.gradle(args, [":fabric:visualTestStatus"])


def probe(args: argparse.Namespace) -> int:
    arguments = ["-RunDirectory", str(args.run)]
    if args.probe == "live" and args.disconnect:
        arguments.append("-Disconnect")
    return process.powershell(f"tests/probe_{args.probe}.ps1", arguments)
