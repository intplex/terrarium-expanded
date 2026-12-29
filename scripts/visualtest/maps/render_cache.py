"""Reuse immutable raster inputs only while one selected layer set renders."""

from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

_inputs: ContextVar[dict[tuple, Any] | None] = ContextVar("render_inputs", default=None)


@contextmanager
def shared_inputs():
    """Release raster references after success or failure; isolate concurrent calls."""
    token = _inputs.set({})
    try:
        yield
    finally:
        _inputs.reset(token)


def lookup(key: tuple) -> Any:
    inputs = _inputs.get()
    return inputs.get(key) if inputs is not None else None


def retain(key: tuple, value: Any) -> Any:
    inputs = _inputs.get()
    if inputs is not None:
        inputs[key] = value
    return value
