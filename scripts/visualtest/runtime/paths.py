"""Canonical checkout paths shared by command and library modules."""

from pathlib import Path

SCRIPT_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = SCRIPT_ROOT.parents[1]


def input_path(value: str) -> Path:
    """Resolve user paths before subprocesses switch to the repository root."""
    return Path(value).expanduser().resolve()
