"""Public arguments for analysis operations."""

from __future__ import annotations

from ...runtime import paths


def register_compare(commands):
    from ..previews import compare

    command = commands.add_parser(
        "compare", help="Compare saved preview numbers and input identities offline"
    )
    command.add_argument(
        "before", type=paths.input_path, help="Verified before preview directory"
    )
    command.add_argument(
        "after", type=paths.input_path, help="Verified after preview directory"
    )
    command.add_argument(
        "--output",
        type=paths.input_path,
        required=True,
        help="New comparison directory, separate from both parents",
    )
    command.add_argument(
        "--allow-change",
        action="append",
        default=[],
        metavar="PATH",
        help="Declare code or an exact preset setting path, e.g. preset.terrain_fixes; repeatable",
    )
    command.add_argument(
        "--require-controlled",
        action="store_true",
        help="Exit 2 without deltas unless all input differences are declared and verified",
    )
    command.set_defaults(handler=compare)


def register_inspect(commands):
    from ..previews import inspect

    command = commands.add_parser(
        "inspect",
        help="Query retained previews, changes and probe records offline as JSON",
        epilog="For terrain PNGs of a block rectangle, use image PREVIEW --block-bounds X0 Z0 X1 Z1 --output DIRECTORY.",
    )
    command.add_argument(
        "bundle",
        type=paths.input_path,
        help="Saved preview, comparison or result directory",
    )
    selection = command.add_mutually_exclusive_group()
    selection.add_argument("--at", type=int, nargs=2, metavar=("X", "Z"))
    selection.add_argument(
        "--transect", type=int, nargs=4, metavar=("X0", "Z0", "X1", "Z1")
    )
    selection.add_argument(
        "--block-bounds",
        type=int,
        nargs=4,
        metavar=("X0", "Z0", "X1", "Z1"),
        help="Half-open rectangle, clipped to the parent footprint",
    )
    command.add_argument(
        "--rank",
        help="height-step,water-plateau,ocean-boundary,bed-shift,ocean-flip,water-gain,water-loss,biome-transition; optionally restrict with --block-bounds",
    )
    command.add_argument(
        "--fields",
        help="Unique comma-separated field names; missing layers remain unavailable",
    )
    command.add_argument(
        "--limit",
        type=int,
        default=100,
        help="Maximum returned records, 1..1000 (default: 100)",
    )
    command.add_argument(
        "--continuation",
        help="Opaque continuation pinned to query and parent index digest",
    )
    command.add_argument(
        "--output",
        type=paths.input_path,
        help="New independent directory for query, JSON, Markdown and coordinate image",
    )
    command.add_argument(
        "--probe", help="Read a matching retained probe; never request or execute it"
    )
    command.add_argument(
        "--expectations",
        type=paths.input_path,
        help="Explicit version 1 numeric checks with units and minSamples",
    )
    command.add_argument(
        "--require-conclusion",
        action="store_true",
        help="Exit 0 passed, 2 unresolved/no checks, 3 failed; invalid input exits 1",
    )
    command.set_defaults(handler=inspect)


def register_parity(commands):
    from ..previews import parity

    command = commands.add_parser(
        "parity",
        help="Check exact preview model parity against a closed diagnostic run offline",
        description="Compare retained numeric samples by exact X/Z with production reference samples. "
        "Requires successful closed diagnostics with source-samples and columns; compact maps omit these inputs. "
        "Never launches Java or Minecraft. Exit 0: controlled exact parity, 1: invalid, 2: incomplete/uncontrolled, 3: verified mismatch.",
    )
    command.add_argument(
        "preview", type=paths.input_path, help="Retained numeric preview directory"
    )
    command.add_argument(
        "--run",
        type=paths.input_path,
        required=True,
        help="Closed diagnostic run directory",
    )
    command.add_argument(
        "--output",
        type=paths.input_path,
        required=True,
        help="New independent parity evidence directory",
    )
    command.set_defaults(handler=parity)
