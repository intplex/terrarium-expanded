"""Contained evidence paths, deterministic file traversal and hashed references."""

from pathlib import Path

from visualtest.maps.map_retention import _no_links, _tree_files
from visualtest.previews.bundle import _logical_path, digest, filesystem_path


def _safe_path(path):
    _no_links(filesystem_path(path))
    return Path(path)


def _files(path):
    for item in _tree_files(filesystem_path(path)):
        yield _logical_path(item)


def _reference(root, path):
    return {"path": path.relative_to(root).as_posix(), "sha256": digest(path)}
