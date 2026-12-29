"""Public arguments for previews operations."""

from __future__ import annotations

import argparse

from ...runtime import paths
from .common import (
    build_options,
    map_output_options,
)


def register_preview(commands):
    from ..previews import preview

    command = commands.add_parser(
        "preview",
        help="Sample production Earth terrain without a client, server or world",
    )
    command.add_argument(
        "--scenario",
        help="Catalogue ID or scenario JSON file; area-only requests use gibraltar-z10-vanilla",
    )
    command.add_argument(
        "--block-bounds",
        nargs=4,
        type=int,
        metavar=("X0", "Z0", "X1", "Z1"),
        help="Scored half-open bounds; regional requests use one frozen profile across tiles",
    )
    command.add_argument(
        "--blocks-per-pixel",
        type=int,
        choices=(1, 2, 4, 8, 16, 32, 64),
        default=None,
        help="Minimum static overview spacing; the native block grid is unchanged",
    )
    command.add_argument(
        "--output",
        type=paths.input_path,
        help="New preview bundle directory (required unless resuming)",
    )
    command.add_argument(
        "--sample-percent",
        type=float,
        default=None,
        help="Deterministic percentage of native blocks observed within chunks (0 < percent <= 100; default 100); frozen on resume",
    )
    command.add_argument(
        "--bounds",
        nargs=4,
        type=float,
        metavar=("WEST", "SOUTH", "EAST", "NORTH"),
        help="Nonwrapping geographic bounds in degrees",
    )
    command.add_argument(
        "--preset",
        choices=("canadian-arctic",),
        help="Geographic area preset; generation settings still come from the scenario",
    )
    command.add_argument(
        "--zoom",
        type=int,
        choices=range(8, 13),
        help="Override zoom on an editable server-earth template; otherwise inherit",
    )
    command.add_argument(
        "--tile-blocks",
        type=int,
        help="Regional tile edge, multiples of 16 in 16..512 (default 512)",
    )
    command.add_argument(
        "--plan-only",
        action="store_true",
        help="Freeze a regional workload offline without starting Java or downloading geographic data",
    )
    command.add_argument(
        "--resume", type=paths.input_path, help="Continue a frozen regional preview"
    )
    command.add_argument(
        "--max-tiles",
        type=int,
        help="Strictly positive bounded batch budget; execution defaults to one tile",
    )
    command.add_argument(
        "--workers",
        type=int,
        help="Terrain and geographic I/O workers, 1..32 (default one or frozen plan)",
    )
    command.add_argument(
        "--source-cache-mb",
        type=int,
        help="Downloaded source-cache limit in MiB after each tile (default 256 or frozen plan)",
    )
    command.add_argument(
        "--keep-source-cache",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Keep the bounded source cache between batches; default removes it after the JVM exits",
    )
    command.add_argument(
        "--tile", action="append", help="Select a planned tile ID on resume; repeatable"
    )
    command.add_argument(
        "--retry-failed",
        action="store_true",
        help="Retry failed regional attempts with fresh immutable attempt IDs",
    )
    command.add_argument(
        "--retry-interrupted",
        action="store_true",
        help="Retry interrupted attempts after their owners exit; preserve stale locks and attempts",
    )
    command.add_argument(
        "--layers",
        help="Comma-separated topography,height,hillshade,slope,water,water-height,coastline,bathymetry,biomes,quality; default: topography; all selects installed layers; none retains numeric planes only",
    )
    command.add_argument(
        "--source-provenance",
        action="store_true",
        help="Replay at most 4096 frozen retained points; separate source inventory and clock",
    )
    build_options(command)
    map_output_options(command, resumable=True)
    command.set_defaults(handler=preview)


def register_image(commands):
    from ..previews import image

    command = commands.add_parser(
        "image",
        help="Export a region of a saved block preview as PNGs, JSON and a local pan/zoom report",
        description="Inspect any rectangle of a native preview without Java or a browser. "
        "Omit bounds for the whole preview. Images are north up, with X east and Z south.",
    )
    command.add_argument(
        "preview", type=paths.input_path, help="Saved preview directory"
    )
    region = command.add_mutually_exclusive_group()
    region.add_argument(
        "--block-bounds",
        type=int,
        nargs=4,
        metavar=("X0", "Z0", "X1", "Z1"),
        help="Half-open block rectangle clipped to the preview",
    )
    region.add_argument(
        "--bounds",
        type=float,
        nargs=4,
        metavar=("WEST", "SOUTH", "EAST", "NORTH"),
        help="Geographic rectangle in degrees, projected at the saved Earth zoom",
    )
    command.add_argument(
        "--layers",
        help="Comma-separated topography (default),height,hillshade,slope,water,water-height,"
        "coastline,bathymetry,biomes,quality or all. Biomes require retained IDs.",
    )
    size = command.add_mutually_exclusive_group()
    size.add_argument(
        "--blocks-per-pixel",
        type=int,
        choices=(1, 2, 4, 8, 16, 32, 64),
        default=1,
        help="Minimum spacing. Increases to fit 1,048,576 image pixels.",
    )
    size.add_argument(
        "--scale",
        type=int,
        default=1,
        metavar="N",
        help="Magnify each native block to N by N pixels, 1..16 within the pixel budget",
    )
    command.add_argument(
        "--output",
        type=paths.input_path,
        required=True,
        help="New separate directory for aligned PNGs, image.json and report.html",
    )
    command.set_defaults(handler=image)


def register_render(commands):
    from ..previews import render

    command = commands.add_parser(
        "render",
        help="Redraw retained maps and an offline layer/coordinate viewer without Java, downloads or Minecraft",
        epilog="For a region or standalone PNGs without the full viewer, use image --help.",
    )
    command.add_argument(
        "preview", type=paths.input_path, help="Verified preview bundle directory"
    )
    command.add_argument(
        "--output",
        type=paths.input_path,
        required=True,
        help="New rendered report directory",
    )
    command.add_argument(
        "--layers",
        help="Comma-separated topography,height,hillshade,slope,water,water-height,coastline,bathymetry,biomes,quality; default: topography; all requires every installed layer's retained planes",
    )
    map_output_options(command)
    command.set_defaults(handler=render)
