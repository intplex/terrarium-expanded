"""Parse public commands and preserve machine-readable errors and exit codes."""

from __future__ import annotations

import os
import sys

from ..runtime.errors import CommandError
from .arguments import parser


def main(argv: list[str] | None = None) -> int:
    invocation = list(sys.argv[1:] if argv is None else argv)
    command_arguments = invocation[:]
    while command_arguments and command_arguments[0].startswith("--output-level"):
        count = 2 if command_arguments[0] == "--output-level" else 1
        del command_arguments[:count]
    inspection_requested = bool(command_arguments and command_arguments[0] == "inspect")
    try:
        args = parser().parse_args(invocation)
    except SystemExit as error:
        if error.code and inspection_requested:
            import json

            print(
                json.dumps(
                    dict(
                        schemaVersion=1,
                        kind="error",
                        status="invalid",
                        error="Invalid inspect arguments; see stderr",
                        exitCode=1,
                    )
                )
            )
            return 1
        raise
    args.invocation = invocation
    previous_output = os.environ.get("VISUALTEST_OUTPUT_LEVEL")
    os.environ["VISUALTEST_OUTPUT_LEVEL"] = args.output_level
    try:
        return args.handler(args)
    except (CommandError, OSError, ValueError) as error:
        print(f"visualtest: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print(
            "visualtest: interrupted; check the owning run before starting another.",
            file=sys.stderr,
        )
        return 130
    finally:
        if previous_output is None:
            os.environ.pop("VISUALTEST_OUTPUT_LEVEL", None)
        else:
            os.environ["VISUALTEST_OUTPUT_LEVEL"] = previous_output
