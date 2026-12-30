"""Dispatch supported manifests into verified offline inspection sources."""

from __future__ import annotations

import re
from pathlib import Path

from visualtest.previews.bundle import (
    digest,
    entry,
    read_json,
    read_preview,
    verify_reference,
)

from .comparison import _comparison_plane
from .metadata import _grid, _public_metadata
from .regional import _regional
from .source import InspectionSource


def load_source(path, block_bounds=None):
    """Load one supported manifest; reject versions before inspecting planes."""
    path = Path(path).resolve(strict=True)
    if path.is_dir():
        candidates = [
            path / name
            for name in ("preview.json", "comparison.json")
            if (path / name).is_file()
        ]
        if len(candidates) != 1:
            raise ValueError(
                "Inspection directory requires exactly one supported manifest"
            )
        index_path = candidates[0]
    else:
        index_path = path
    root, pinned = index_path.parent, digest(index_path)
    index = read_json(index_path, max_bytes=64 * 1024 * 1024)
    kind = index.get("kind")
    if kind not in ("preview", "preview-regional", "preview-comparison"):
        raise ValueError(f"Unsupported inspection manifest kind: {kind}")
    entry(index, kind)
    if block_bounds is not None:
        block_bounds = dict(block_bounds)
    if kind == "preview":
        if index_path.name != "preview.json":
            raise ValueError("Preview entry point must be preview.json")
        index, tile = read_preview(root)
        grid = _grid(
            dict(
                tile.receipt["grid"],
                blockBounds=tile.receipt["blockBounds"],
                zoom=tile.effective_settings()["zoom"],
            )
        )
        owner = dict(
            id="0000",
            bounds=tile.receipt["blockBounds"],
            sampleWindow=dict(
                minColumn=0,
                maxColumnExclusive=grid["width"],
                minRow=0,
                maxRowExclusive=grid["height"],
            ),
            tile=tile,
            receipt=tile.receipt,
            attemptRoot=root,
            reference=index["tiles"][0],
        )
        fields = {
            name: _public_metadata(plane.metadata)
            for name, plane in tile.planes.items()
            if plane.metadata.get("role") != "validity"
        }
        source = InspectionSource(
            root, index_path, index, grid, fields, {"0000": owner}
        )
    elif kind == "preview-regional":
        grid, owners, fields, plan = _regional(root, index, block_bounds)
        source = InspectionSource(root, index_path, index, grid, fields, owners)
        source.input_hashes.update(
            codeIdentity=plan.get("codeIdentity"),
            resources=plan.get("resources"),
            scenario=plan.get("scenario"),
        )
        source.coverage["verificationScope"] = (
            "All owner/receipt metadata; numeric payloads only for intersecting requested tiles."
        )
    else:
        if index.get("status") != "complete":
            raise ValueError("Comparison has no completed aligned numeric products")
        if index.get("classification") not in ("controlled", "descriptive"):
            raise ValueError(
                "Comparison requires explicit controlled or descriptive attribution"
            )
        parents = index.get("parents")
        if not isinstance(parents, dict) or set(parents) != {"before", "after"}:
            raise ValueError("Comparison requires both immutable parent links")
        for parent in parents.values():
            if (
                not isinstance(parent, dict)
                or not isinstance(parent.get("id"), str)
                or not parent["id"]
                or not isinstance(parent.get("indexSha256"), str)
                or not re.fullmatch(r"[0-9a-f]{64}", parent["indexSha256"])
            ):
                raise ValueError("Comparison parent identity or digest is invalid")
        grid = _grid(index.get("grid"))
        products = index.get("products")
        if not isinstance(products, dict):
            raise ValueError("Comparison has no numeric product references")
        planes = read_json(
            verify_reference(root, products.get("planes")), max_bytes=16 * 1024 * 1024
        )
        entry(planes, "preview-comparison-planes")
        if planes["id"] != index["id"] or planes.get("grid") != index.get("grid"):
            raise ValueError("Comparison planes have a different parent or grid")
        metadata = planes.get("fields")
        if not isinstance(metadata, dict) or not 1 <= len(metadata) <= 16:
            raise ValueError("Comparison requires a bounded numeric field inventory")
        if not isinstance(index.get("fields"), dict) or set(index["fields"]) != set(
            metadata
        ):
            raise ValueError(
                "Comparison field summaries differ from retained plane inventory"
            )
        count, shape = grid["width"] * grid["height"], [grid["height"], grid["width"]]
        paths = set()
        for name, field in metadata.items():
            if not isinstance(name, str) or not re.fullmatch(
                r"[A-Za-z][A-Za-z0-9_-]{0,63}", name
            ):
                raise ValueError("Unsupported comparison field name")
            for path in (
                _comparison_plane(root, field, count, shape),
                _comparison_plane(
                    root, field.get("validity"), count, shape, validity=True
                ),
            ):
                if path in paths:
                    raise ValueError("Comparison planes must not alias payloads")
                paths.add(path)
            if field.get("role") not in ("signed-delta", "transition"):
                raise ValueError("Unknown comparison plane role")
            if field["role"] == "signed-delta" and (
                field.get("primitive") != "int64"
                or field.get("units") != "block-y-delta"
            ):
                raise ValueError("Comparison deltas need int64 block-y-delta units")
            if field["role"] == "transition":
                dictionary = field.get("dictionary")
                if (
                    field.get("primitive") != "uint32"
                    or field.get("units") != "transition-index"
                    or not isinstance(dictionary, list)
                    or len(dictionary) > 65536
                    or any(
                        not isinstance(value, str) or len(value) > 2048
                        for value in dictionary
                    )
                    or len(dictionary) != len(set(dictionary))
                ):
                    raise ValueError("Comparison transition dictionary is invalid")
        source = InspectionSource(
            root,
            index_path,
            index,
            grid,
            {name: _public_metadata(field) for name, field in metadata.items()},
            comparison=metadata,
            selection=block_bounds,
        )
        source.coverage = {
            name: value.get("coverage", {})
            for name, value in index.get("fields", {}).items()
        }
    if digest(index_path) != pinned:
        raise ValueError("Parent index changed while reading inspection inputs")
    source.index_sha256 = pinned
    source.parent["indexSha256"] = pinned
    return source
