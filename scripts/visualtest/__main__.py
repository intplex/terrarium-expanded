"""Run the installed visualtest package with python -m visualtest."""

from .commands.entrypoint import main

if __name__ == "__main__":
    raise SystemExit(main())
