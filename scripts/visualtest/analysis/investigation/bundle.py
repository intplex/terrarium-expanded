"""Read retained diagnostic columns and preserve their coordinate contract."""

import gzip
import hashlib
import json
import re
from pathlib import Path

ID = re.compile(r"[a-z0-9][a-z0-9-]{0,79}\Z")


WATER = {"minecraft:water", "minecraft:flowing_water"}


def read_json(path):
    opener = gzip.open if str(path).endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8-sig") as stream:
        return json.load(stream)


def sha256(path):
    with open(path, "rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def validate_columns(document, bounds):
    """Require complete north-up coverage with the parent's exact coordinates."""
    columns = document["columns"]
    width = bounds["maxXExclusive"] - bounds["minX"]
    depth = bounds["maxZExclusive"] - bounds["minZ"]
    if width <= 0 or depth <= 0 or len(columns) != width * depth:
        raise ValueError("Incomplete diagnostic column coverage")
    for i, column in enumerate(columns):
        if (column["x"], column["z"]) != (
            bounds["minX"] + i % width,
            bounds["minZ"] + i // width,
        ):
            raise ValueError(
                "Columns do not match the recorded north-up coordinate sequence"
            )
    if any(
        document["bounds"].get(k) != bounds[k]
        for k in ("minX", "minZ", "maxXExclusive", "maxZExclusive")
    ):
        raise ValueError("Column bounds differ from parent manifest")
    return columns, width, depth


def metadata_path(root, name):
    """Prefer immutable initial metadata when a live review has finalized."""
    retained = root / "review-baseline" / name
    return retained if retained.is_file() else root / name


def load_bundle(path):
    """Read a completed core-only observation without loading its saved world."""
    root = Path(path).resolve(strict=True)
    manifest = read_json(metadata_path(root, "manifest.json"))
    bounds = manifest["region"]["interior"]
    if not manifest["runtime"]["core_only"]:
        raise ValueError("Issue investigation requires the recorded core-only runtime")
    if not manifest["region"]["completion"]["complete"]:
        raise ValueError(
            "Issue investigation requires successfully generated declared chunks"
        )
    document = read_json(root / "data/columns.json.gz")
    columns, width, depth = validate_columns(document, bounds)
    if any(not c["biomeId"].startswith("minecraft:") for c in columns):
        raise ValueError("Non-vanilla sampled biome")
    source_path = root / "data/source-samples.json.gz"
    sources = None
    if source_path.is_file():
        sources = validate_columns(read_json(source_path), bounds)[0]
    return {
        "root": root,
        "manifest": manifest,
        "bounds": bounds,
        "columns": columns,
        "width": width,
        "depth": depth,
        "snapshotTick": document["snapshotTick"],
        "sources": sources,
    }


def inside(bounds, x, z):
    return (
        bounds["minX"] <= x < bounds["maxXExclusive"]
        and bounds["minZ"] <= z < bounds["maxZExclusive"]
    )


def point(column, bounds):
    return {
        "x": column["x"],
        "z": column["z"],
        "u": column["x"] - bounds["minX"],
        "v": column["z"] - bounds["minZ"],
    }


def _forward_neighbors(index, width, column_count):
    """Yield east/south neighbors so each shared column edge is visited once."""
    if index % width + 1 < width:
        yield index + 1
    if index + width < column_count:
        yield index + width
