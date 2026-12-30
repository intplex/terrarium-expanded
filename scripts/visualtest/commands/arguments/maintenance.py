"""Public arguments for maintenance operations."""

from __future__ import annotations

from .common import (
    build_options,
    run_option,
)


def register_check(commands):
    from ..checks import check

    command = commands.add_parser(
        "check", help="Run script maintenance checks; no Minecraft"
    )
    command.add_argument(
        "--group",
        choices=("all", "lint", "python", "powershell", "gradle"),
        default="all",
        help="Check group (default: all); uses local fixtures, never Minecraft",
    )
    build_options(command, policy=False)
    command.set_defaults(handler=check)


def register_probe(commands):
    from ..worlds import probe

    command = commands.add_parser(
        "probe", help="Opt-in diagnostics for a disposable active run"
    )
    probes = command.add_subparsers(dest="probe", required=True)
    for name in ("live", "sharing"):
        child = probes.add_parser(name)
        run_option(child)
        if name == "live":
            child.add_argument(
                "--disconnect",
                action="store_true",
                help="Intentionally fail the disposable run",
            )
        child.set_defaults(handler=probe)
