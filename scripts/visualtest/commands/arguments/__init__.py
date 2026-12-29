"""Compose independently owned command argument groups."""

import argparse

from .analysis import register_compare, register_inspect, register_parity
from .common import output_options
from .maintenance import register_check, register_probe
from .previews import register_image, register_preview, register_render
from .surveys import register_survey
from .verification import register_verify
from .worlds import (
    register_analyze,
    register_capture,
    register_export,
    register_finish,
    register_run,
    register_status,
)


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(
        description="Generate and inspect terrain previews and Minecraft evidence.",
        epilog="Guide: documentation/visualtest/README.md",
    )
    commands = root.add_subparsers(dest="command", required=True)
    register_status(commands)
    register_preview(commands)
    register_image(commands)
    register_render(commands)
    register_compare(commands)
    register_inspect(commands)
    register_parity(commands)
    register_verify(commands)
    register_run(commands)
    register_capture(commands)
    register_finish(commands)
    register_analyze(commands)
    register_export(commands)
    register_survey(commands)
    register_check(commands)
    register_probe(commands)
    output_options(root, root=True)
    return root
