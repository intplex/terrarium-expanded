"""Public arguments for surveys operations."""

from __future__ import annotations

from ...runtime import paths
from .common import (
    backend_option,
    build_options,
    structure_option,
)


def register_survey(commands):
    from ..surveys import survey

    command = commands.add_parser(
        "survey",
        help="Generate regional Squaremap images with bounded storage and resume",
    )
    surveys = command.add_subparsers(dest="survey_action", required=True)
    child = surveys.add_parser(
        "plan", help="Create tile scenarios and workload estimates; no Minecraft"
    )
    child.add_argument(
        "--output", type=paths.input_path, required=True, help="New survey directory"
    )
    child.add_argument("--id", default="terrain-survey", help="Safe survey identifier")
    child.add_argument(
        "--scenario",
        default="gibraltar-z10-vanilla",
        help="Vanilla server-earth scenario template",
    )
    structure_option(child)
    backend_option(child)
    area = child.add_mutually_exclusive_group(required=True)
    area.add_argument(
        "--preset",
        choices=("canadian-arctic",),
        help="Broad overview rectangle, including neighboring seas",
    )
    area.add_argument(
        "--bounds", type=float, nargs=4, metavar=("WEST", "SOUTH", "EAST", "NORTH")
    )
    area.add_argument(
        "--block-bounds",
        type=int,
        nargs=4,
        metavar=("MIN_X", "MIN_Z", "MAX_X", "MAX_Z"),
    )
    child.add_argument("--zoom", type=int, choices=range(8, 13), default=8)
    child.add_argument(
        "--evidence",
        choices=("maps", "diagnostics"),
        default="maps",
        help="Maps keep compact Squaremap evidence; diagnostics retain full bundles (default: maps)",
    )
    child.add_argument(
        "--screenshots",
        action="store_true",
        help="Plan client screenshots for diagnostics (client runs are unavailable on Minecraft 1.21.1)",
    )
    child.add_argument(
        "--blocks-per-pixel",
        type=int,
        choices=(1, 2, 4, 8, 16, 32, 64),
        default=8,
        help="Regional overview resolution; original map tiles stay full detail (default: 8)",
    )
    child.add_argument(
        "--tile-blocks",
        type=int,
        default=512,
        help="Scored tile edge, 16..512 in multiples of 16",
    )
    child.add_argument(
        "--sample-grid",
        type=int,
        nargs=2,
        metavar=("COLUMNS", "ROWS"),
        help="Sample spaced tiles instead of full contiguous coverage",
    )
    child.set_defaults(handler=survey)
    child = surveys.add_parser(
        "run", help="Run a bounded sequential batch and retain progress"
    )
    child.add_argument(
        "directory", type=paths.input_path, help="Directory containing plan.json"
    )
    child.add_argument(
        "--max-tiles",
        type=int,
        default=1,
        help="Maximum pending or resumed tiles to process this invocation (default: 1)",
    )
    child.add_argument(
        "--tile", action="append", help="Restrict to these planned tile IDs; repeatable"
    )
    child.add_argument(
        "--retry-failed",
        action="store_true",
        help="Retry closed failed tiles; failed generation uses a new world",
    )
    child.add_argument(
        "--retry-interrupted",
        action="store_true",
        help="Retry an unfinished pre-reboot attempt in a fresh world after verifying its owners are gone",
    )
    child.add_argument(
        "--continue-on-failure",
        action="store_true",
        help="Collect other planned tiles after a closed tile failure; preserve failure status",
    )
    child.add_argument(
        "--geography",
        action="store_true",
        help="Run optional retained geographic diagnostics per tile",
    )
    child.add_argument(
        "--source-provenance",
        action="store_true",
        help="Opt into bounded source replay in each new tile",
    )
    child.add_argument(
        "--no-export",
        action="store_true",
        help="Keep raw bundles in build only, without compact publication or cleanup",
    )
    child.add_argument(
        "--keep-worlds",
        action="store_true",
        help="Retain new map scratch worlds after compact export for debugging (default: release)",
    )
    child.add_argument(
        "--eula",
        type=paths.input_path,
        help="Existing accepted EULA file (default: root eula.txt, then build/visual-test-config/eula.txt)",
    )
    build_options(child)
    child.set_defaults(handler=survey)
    child = surveys.add_parser(
        "report", help="Rebuild an offline large-region atlas from retained progress"
    )
    child.add_argument("directory", type=paths.input_path)
    child.add_argument(
        "--max-captures",
        type=int,
        default=6,
        help="Maximum useful representative screenshots (default: 6)",
    )
    child.add_argument(
        "--require-complete",
        action="store_true",
        help="Exit 2 for pending tiles, 3 for failed tiles",
    )
    child.set_defaults(handler=survey)
