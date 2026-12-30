"""Public arguments for worlds operations."""

from __future__ import annotations

import argparse

from ...runtime import paths
from .common import (
    backend_option,
    build_options,
    run_option,
    structure_option,
    wait_seconds,
)


def register_status(commands):
    from ..worlds import status

    command = commands.add_parser(
        "status", help="Read backend support or run/session status; no Minecraft"
    )
    command.add_argument(
        "--run",
        type=paths.input_path,
        help="Inspect this run/session instead of backend versions",
    )
    build_options(command)
    command.set_defaults(handler=status)


def register_run(commands):
    from ..worlds import run_world

    command = commands.add_parser(
        "run", help="Generate a fresh world and overhead maps on a headless server"
    )
    command.add_argument(
        "scenario",
        nargs="?",
        default="bundled-defaults",
        help="Catalogue ID or JSON file",
    )
    command.add_argument(
        "--eula",
        type=paths.input_path,
        help="Existing accepted EULA file (default: root eula.txt, then build/visual-test-config/eula.txt)",
    )
    command.add_argument(
        "--screenshots",
        action="store_true",
        help="Request client screenshots (unavailable on Minecraft 1.21.1)",
    )
    command.add_argument(
        "--map-only",
        action="store_true",
        help="Only render Squaremap and save; use a map scenario from survey plan",
    )
    command.add_argument(
        "--live",
        action="store_true",
        help="Request live review (unavailable on Minecraft 1.21.1)",
    )
    command.add_argument(
        "--failure-probes",
        action="store_true",
        help="Enable deliberate failure probes in a disposable live run",
    )
    command.add_argument(
        "--source-provenance",
        action="store_true",
        help="Record bounded production sampling replay details (extra source reads)",
    )
    build_options(command)
    structure_option(command)
    backend_option(command)
    command.add_argument(
        "--resolved-backend", choices=("server", "client"), help=argparse.SUPPRESS
    )
    command.set_defaults(handler=run_world)


def register_capture(commands):
    from ..worlds import capture

    command = commands.add_parser(
        "capture", help="Take a coordinate-linked screenshot in a live run"
    )
    run_option(command)
    command.add_argument(
        "--request", type=paths.input_path, required=True, help="Capture request JSON"
    )
    command.add_argument("--wait-seconds", type=wait_seconds, default=300)
    command.set_defaults(handler=capture)


def register_finish(commands):
    from ..worlds import finish

    command = commands.add_parser("finish", help="Save and close a live run normally")
    run_option(command)
    command.add_argument("--wait-seconds", type=wait_seconds, default=300)
    command.set_defaults(handler=finish)


def register_analyze(commands):
    from ..worlds import analyze

    command = commands.add_parser(
        "analyze", help="Measure a retained bundle; no Minecraft"
    )
    run_option(command)
    command.add_argument(
        "--case",
        choices=("terrain", "coast", "cave", "monuments"),
        default="terrain",
        help="Investigation type (default: terrain); named issue-inspired cases remain available",
    )
    command.add_argument(
        "--finding-id", required=True, help="New unique evidence identifier"
    )
    command.add_argument(
        "--compare-run", type=paths.input_path, help="Matching control run"
    )
    command.add_argument(
        "--receipt", type=paths.input_path, help="Matching capture receipt"
    )
    command.add_argument(
        "--geography",
        action="store_true",
        help="Add masked terrain metrics, mapped plateaus and a diagnostic transect",
    )
    command.add_argument(
        "--shoreline",
        type=paths.input_path,
        help="Optional documented WGS84 land GeoJSON; requires --geography",
    )
    command.add_argument(
        "--shoreline-buffer-meters",
        type=float,
        help="Exclude uncertain shoreline vicinity (default: 1000); requires --geography",
    )
    command.add_argument(
        "--min-step",
        type=int,
        help="Minimum step for geographic inspection leads (default: 4)",
    )
    command.add_argument(
        "--min-run",
        type=int,
        help="Minimum straight run in blocks for inspection leads (default: 32)",
    )
    command.add_argument(
        "--expectations",
        type=paths.input_path,
        help="Evaluate explicit metric bounds from a JSON file; no implicit baselines",
    )
    command.add_argument(
        "--require-conclusion",
        action="store_true",
        help="Require evaluated checks: exit 2 unresolved, 3 failed, 0 passed",
    )
    command.set_defaults(handler=analyze)


def register_export(commands):
    from ..worlds import export

    command = commands.add_parser(
        "export", help="Verify/copy a closed bundle into ignored evidence"
    )
    run_option(command)
    command.set_defaults(handler=export)
