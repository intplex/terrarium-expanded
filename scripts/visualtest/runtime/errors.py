"""Failures presented by command adapters without a Python traceback."""


class CommandError(Exception):
    """A setup error shown without a Python traceback."""
