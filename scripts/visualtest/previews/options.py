"""Execution-only worker and source-cache settings for standalone previews."""

from collections.abc import Mapping
from typing import Any, TypedDict

from visualtest.runtime.files import integer

MAX_WORKERS = 32
DEFAULT_WORKERS = 1
DEFAULT_SOURCE_CACHE_MB = 256


class ExecutionOptions(TypedDict):
    workers: int
    sourceCacheMb: int
    keepSourceCache: bool


def stored_workers(document: Mapping[str, Any], fallback=DEFAULT_WORKERS) -> int:
    """Read historical settings without rewriting frozen plans or receipts."""
    return integer(
        document.get("workers", document.get("ioWorkers", fallback)),
        "workers",
        1,
        MAX_WORKERS,
    )


def execution_options(
    workers: int = DEFAULT_WORKERS,
    source_cache_mb: int = DEFAULT_SOURCE_CACHE_MB,
    keep_source_cache: bool = False,
) -> ExecutionOptions:
    """One worker count controls both terrain snapshots and geographic I/O."""
    integer(workers, "workers", 1, MAX_WORKERS)
    integer(source_cache_mb, "source cache MiB", 1, (1 << 31) - 1)
    if type(keep_source_cache) is not bool:
        raise ValueError("keep_source_cache must be a boolean")
    return {
        "workers": workers,
        "sourceCacheMb": source_cache_mb,
        "keepSourceCache": keep_source_cache,
    }
