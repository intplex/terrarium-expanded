"""Remove disposable source downloads after an isolated preview worker exits."""

from __future__ import annotations

import os
import stat
from pathlib import Path

from visualtest.runtime.files import _resolved_path, filesystem_path, read_json
from visualtest.runtime.leases import FileLease

DATASETS = ("terrarium", "surface_water", "ecoregions", "coastline")
DOWNLOAD_SUFFIXES = (".png", ".bin.gz", ".png.missing", ".png.part", ".bin.gz.part")
CACHE_POLICY = "preview-owned-source-cache-v1"


def _attributes(path: Path):
    attributes = filesystem_path(path).lstat()
    if stat.S_ISLNK(attributes.st_mode) or (
        getattr(attributes, "st_file_attributes", 0) & 0x400
    ):
        raise ValueError(f"Redirected source cache entry: {path}")
    return attributes


def _downloads(directory: Path, cache: Path):
    """Inventory before deleting, preserving unknown files and every redirect."""
    files, directories = [], []
    pending = [directory]
    while pending:
        parent = pending.pop()
        _attributes(parent)
        if not _resolved_path(parent).is_relative_to(cache):
            raise ValueError("Source cache entry escapes its owned directory")
        directories.append(parent)
        for item in filesystem_path(parent).iterdir():
            path = parent / item.name
            attributes = _attributes(path)
            if stat.S_ISDIR(attributes.st_mode):
                pending.append(path)
            elif stat.S_ISREG(attributes.st_mode) and path.name.endswith(
                DOWNLOAD_SUFFIXES
            ):
                files.append((path, attributes.st_size))
    return files, directories


def cleanup_source_cache(
    output: Path, *, keep_source_cache: bool, worker_finished: bool
) -> dict:
    """Purge owned downloads only; retain evidence, config and recovery registries.

    Old runtimes without an ownership marker are intentionally left intact.
    Cleanup outcomes are operational metadata, separate from immutable receipts.
    """
    if keep_source_cache:
        return {"status": "retained", "reason": "keep-source-cache"}
    if not worker_finished:
        return {"status": "deferred", "reason": "worker exit is unconfirmed"}
    try:
        output = Path(os.path.abspath(output))
        _attributes(output)
        runtime = output / "runtime-data"
        if not filesystem_path(runtime).exists():
            return {"status": "empty", "removedFiles": 0, "removedBytes": 0}
        _attributes(runtime)
        # Hold Java's exclusive lease throughout inventory and deletion. Missing
        # legacy lease files stay untouched rather than assuming ownership.
        with FileLease(runtime / "worker.lock", create=False):
            return _cleanup_owned_cache(runtime)
    except (OSError, ValueError) as error:
        return {"status": "deferred", "reason": str(error)}


def _cleanup_owned_cache(runtime):
    marker = runtime / ".preview-cache-owner.json"
    if not filesystem_path(marker).exists():
        return {"status": "unmanaged", "reason": "no preview cache owner"}
    _attributes(marker)
    owner = read_json(marker)
    cache = runtime / "cache"
    if (
        owner.get("schemaVersion") != 1
        or owner.get("kind") != "preview-runtime-cache-owner"
        or owner.get("policy") != CACHE_POLICY
        or owner.get("runtimeDirectory") != str(_resolved_path(runtime))
        or owner.get("cacheDirectory") != str(_resolved_path(cache, strict=False))
    ):
        return {"status": "unmanaged", "reason": "preview cache owner differs"}
    if not filesystem_path(cache).exists():
        return {"status": "empty", "removedFiles": 0, "removedBytes": 0}
    _attributes(cache)
    base = cache / "terrarium_expanded"
    if not filesystem_path(base).exists():
        return {"status": "empty", "removedFiles": 0, "removedBytes": 0}
    _attributes(base)
    owned_cache = _resolved_path(cache)
    files, directories = [], []
    for dataset in DATASETS:
        directory = base / dataset
        if filesystem_path(directory).exists():
            downloaded, visited = _downloads(directory, owned_cache)
            files.extend(downloaded)
            directories.extend(visited)
    removed_files = removed_bytes = 0
    for path, size in files:
        _attributes(path)
        if not _resolved_path(path).is_relative_to(owned_cache):
            raise ValueError("Source download escapes its owned cache")
        filesystem_path(path).unlink()
        removed_files += 1
        removed_bytes += size
    for directory in reversed(directories):
        try:
            filesystem_path(directory).rmdir()
        except OSError:
            pass  # Unknown files keep their containing directories intact.
    return {
        "status": "cleaned",
        "removedFiles": removed_files,
        "removedBytes": removed_bytes,
    }
