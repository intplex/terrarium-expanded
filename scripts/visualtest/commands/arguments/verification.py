"""Public arguments for verification operations."""

from __future__ import annotations

from ...runtime import paths
from .common import (
    build_options,
)


def register_verify(commands):
    from ..verification import verify

    command = commands.add_parser(
        "verify",
        help="Observe terrain, structures and timed fluid changes in Minecraft",
        description="Validate retained preview inputs and run implemented measurements in fresh dedicated servers. "
        "--water-placement compares mapped bands with actual water, gaps, ice and bed support in one snapshot. "
        "--caves captures bounded voxels and searches geometric drainage paths offline. "
        "--aquifers budgets two sequential fresh worlds, toggling only generation.aquifers; other probes run on the primary. "
        "--vegetation scans placed plants above measured ground and writes cover/canopy maps. "
        "--structures counts actual starts and crossing boxes, preserving structure and village settings. "
        "--fluid-ticks N compares fluid snapshots across 1-1200 ordinary server ticks. "
        "Screenshots are unavailable.",
    )
    command.add_argument(
        "preview", type=paths.input_path, help="Retained numeric preview directory"
    )
    command.add_argument(
        "--block-bounds",
        required=True,
        type=int,
        nargs=4,
        metavar=("X0", "Z0", "X1", "Z1"),
        help="Nonempty half-open selection inside the parent, at most 512 blocks per axis",
    )
    command.add_argument(
        "--output",
        type=paths.input_path,
        required=True,
        help="New independent evidence directory",
    )
    command.add_argument(
        "--halo-chunks",
        type=int,
        default=2,
        help="Declared generation halo, 0..8 (default 2)",
    )
    command.add_argument(
        "--eula",
        type=paths.input_path,
        help="Existing accepted EULA file; never accepted automatically",
    )
    for name in (
        "water-placement",
        "caves",
        "aquifers",
        "vegetation",
        "structures",
    ):
        command.add_argument(
            "--" + name,
            action="store_true",
            help=(
                "Observe mapped bed openings and bounded geometric paths; preserves generation settings"
                if name == "caves"
                else (
                    "Compare full-height fluid intervals in two fresh worlds; enabled minus disabled"
                    if name == "aquifers"
                    else (
                        "Observe placed plant categories, overlapping cover and canopy heights above measured ground"
                        if name == "vegetation"
                        else (
                            "Observe actual deduplicated structure starts and crossing boxes; preserves generation and village settings"
                            if name == "structures"
                            else "Compare mapped water bands with actual water, gaps, ice and supporting blocks at one observation"
                        )
                    )
                )
            ),
        )
    command.add_argument(
        "--fluid-ticks",
        type=int,
        help="Observe fluid changes over N elapsed ordinary server ticks (1-1200); preflight both snapshots",
    )
    build_options(command)
    command.set_defaults(handler=verify)
