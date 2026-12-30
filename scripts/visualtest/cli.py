#!/usr/bin/env python3
"""Source-checkout entry point; the installed command is visualtest."""

import sys
from pathlib import Path

# Direct file execution puts this directory, rather than scripts/, on sys.path.
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from visualtest.commands.entrypoint import main

if __name__ == "__main__":
    raise SystemExit(main())
