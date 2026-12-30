"""Shared path, build, backend and presentation argument definitions."""

from __future__ import annotations

import argparse
import os

from ...runtime import paths


def build_options(command: argparse.ArgumentParser, policy: bool = True) -> None:
    command.add_argument(
        "--java-home", type=paths.input_path, help="Java 21+ JDK directory"
    )
    command.add_argument(
        "--gradle-user-home", type=paths.input_path, help="Gradle dependency cache"
    )
    command.add_argument(
        "--offline",
        action="store_true",
        help="Use cached Gradle dependencies; geographic data still uses online/cache",
    )
    if policy:
        command.add_argument(
            "--visual-tests",
            choices=("auto", "true", "false"),
            help="Override backend policy; omission respects Gradle properties",
        )


def run_option(command: argparse.ArgumentParser) -> None:
    command.add_argument(
        "--run", type=paths.input_path, required=True, help="Owning run directory"
    )


def structure_option(command: argparse.ArgumentParser) -> None:
    command.add_argument(
        "--structures",
        choices=("on", "off", "scenario"),
        default="scenario",
        help="Enable/disable structure generation, or keep the scenario setting (default)",
    )


def backend_option(command: argparse.ArgumentParser) -> None:
    command.add_argument(
        "--backend",
        choices=("auto", "server", "client"),
        default="auto",
        help="auto (default) uses the dedicated server. Client runs are unavailable on Minecraft 1.21.1.",
    )


def output_options(command: argparse.ArgumentParser, *, root=False) -> None:
    command.add_argument(
        "--output-level",
        choices=("normal", "debug"),
        default=(
            os.environ.get("VISUALTEST_OUTPUT_LEVEL", "normal")
            if root
            else argparse.SUPPRESS
        ),
        help="Normal: outcomes, warnings and crashes; debug: full diagnostics (default: normal)",
    )
    for action in command._actions:
        if isinstance(action, argparse._SubParsersAction):
            for child in action.choices.values():
                output_options(child)


def wait_seconds(value: str) -> int:
    number = int(value)
    if not 1 <= number <= 3600:
        raise argparse.ArgumentTypeError("wait seconds must be between 1 and 3600")
    return number


def map_output_options(command, *, resumable=False):
    command.add_argument(
        "--map-details",
        choices=("none", "json", "html", "all"),
        default=None if resumable else "none",
        help="Optional dense per-layer inspectors: none (default), json, html or all. Reports include a bounded offline map viewer; verified numeric planes remain retained.",
    )
    command.add_argument(
        "--uncertainty-overlay",
        choices=("on", "off"),
        default=None if resumable else "on",
        help="Generate source-uncertainty PNG overlays (default on); reports can toggle them. Off retains uncertainty counts.",
    )
