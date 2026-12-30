"""Validate immutable survey plans and bounded retained metadata paths."""

from __future__ import annotations

import hashlib
import json
import os
import re
import struct
from pathlib import Path
from typing import Any, Literal, overload
from urllib.parse import quote

from visualtest.runtime.backends import backend_identity

LAYERS = {
    "surface": ("Squaremap surface", "images/surface.png"),
    "ground": ("Accepted ground height", "images/ground-height.png"),
    "water": ("Selected water / ice", "images/surface-water.png"),
    "biomes": ("Generated biome", "images/surface-biomes.png"),
}


BOUND_KEYS = ("minX", "minZ", "maxXExclusive", "maxZExclusive")


SAFE_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,79}\Z")


@overload
def _json_with_sha(
    path: Path,
    *,
    optional: Literal[False] = False,
) -> tuple[dict[str, Any], str]: ...


@overload
def _json_with_sha(
    path: Path,
    *,
    optional: Literal[True],
) -> tuple[dict[str, Any] | None, str | None]: ...


def _json_with_sha(
    path: Path,
    *,
    optional: bool = False,
) -> tuple[dict[str, Any] | None, str | None]:
    if optional and not path.is_file():
        return None, None
    if path.stat().st_size > 32 * 1024 * 1024:
        raise ValueError(f"Survey metadata is too large: {path.name}")
    raw = path.read_bytes()
    data = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError(f"Expected an object in {path.name}")
    return data, hashlib.sha256(raw).hexdigest()


@overload
def _json(path: Path, *, optional: Literal[False] = False) -> dict[str, Any]: ...


@overload
def _json(path: Path, *, optional: Literal[True]) -> dict[str, Any] | None: ...


def _json(path: Path, *, optional: bool = False) -> dict[str, Any] | None:
    if optional:
        return _json_with_sha(path, optional=True)[0]
    return _json_with_sha(path)[0]


def _hash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _bounds(value):
    if not isinstance(value, dict) or any(
        type(value.get(k)) is not int for k in BOUND_KEYS
    ):
        raise ValueError("Survey bounds require integer half-open block coordinates")
    result = {k: value[k] for k in BOUND_KEYS}
    if (
        result["maxXExclusive"] <= result["minX"]
        or result["maxZExclusive"] <= result["minZ"]
    ):
        raise ValueError("Survey bounds must have positive width and depth")
    return result


def _area(bounds):
    return (bounds["maxXExclusive"] - bounds["minX"]) * (
        bounds["maxZExclusive"] - bounds["minZ"]
    )


def _plan(directory):
    plan = _json(directory / "plan.json")
    backend_identity(plan)
    if type(plan.get("schemaVersion")) is not int or plan["schemaVersion"] != 1:
        raise ValueError("Unsupported survey plan schema")
    original = {k: v for k, v in plan.items() if k != "planDigest"}
    digest = hashlib.sha256(
        json.dumps(
            original, sort_keys=True, separators=(",", ":"), ensure_ascii=True
        ).encode()
    ).hexdigest()
    if plan.get("planDigest") != digest:
        raise ValueError("Survey plan digest differs; original planning inputs changed")
    bounds = _bounds(plan.get("blockBounds"))
    size, zoom = plan.get("tileBlocks"), plan.get("zoom")
    if type(size) is not int or not 16 <= size <= 512 or size % 16:
        raise ValueError("Survey tiles must span 16..512 blocks in multiples of 16")
    if type(zoom) is not int or not 8 <= zoom <= 12:
        raise ValueError("Survey Earth zoom must be 8..12")
    if plan.get("evidenceMode", "diagnostics") not in ("maps", "diagnostics"):
        raise ValueError("Survey evidence mode must be maps or diagnostics")
    if plan.get("evidenceMode") == "maps":
        factor = plan.get("image", {}).get("blocksPerPixel")
        if type(factor) is not int or factor not in (1, 2, 4, 8, 16, 32, 64):
            raise ValueError(
                "Map overview blocksPerPixel must be a power of two in 1..64"
            )
    tiles = plan.get("tiles")
    if not isinstance(tiles, list) or not 1 <= len(tiles) <= 4096:
        raise ValueError("A survey report requires 1..4096 planned tiles")
    ids, cells = set(), set()
    for tile in tiles:
        identifier = tile.get("id")
        gx, gz = tile.get("gridX"), tile.get("gridZ")
        if (
            not isinstance(identifier, str)
            or not SAFE_ID.fullmatch(identifier)
            or identifier in ids
        ):
            raise ValueError("Survey tile IDs must be unique safe identifiers")
        if (
            type(gx) is not int
            or type(gz) is not int
            or gx < 0
            or gz < 0
            or (gx, gz) in cells
        ):
            raise ValueError("Survey grid cells must be unique nonnegative integers")
        ids.add(identifier)
        cells.add((gx, gz))
        x, z = bounds["minX"] + gx * size, bounds["minZ"] + gz * size
        expected = {
            "minX": x,
            "minZ": z,
            "maxXExclusive": min(x + size, bounds["maxXExclusive"]),
            "maxZExclusive": min(z + size, bounds["maxZExclusive"]),
        }
        if (
            x >= bounds["maxXExclusive"]
            or z >= bounds["maxZExclusive"]
            or _bounds(tile.get("bounds")) != expected
        ):
            raise ValueError(
                "Survey tile bounds differ from their declared nonoverlapping grid cell"
            )
    return plan


def _relative_url(directory, path):
    try:
        relative = os.path.relpath(path, directory).replace(os.sep, "/")
    except ValueError as error:
        raise ValueError(
            "Survey evidence must be on the same filesystem drive as its report"
        ) from error
    return quote(relative, safe="/.-_")


def _bundle_file(bundle, relative):
    if (
        not isinstance(relative, str)
        or not relative
        or "\\" in relative
        or ":" in relative
    ):
        return None
    path = (bundle / relative).resolve()
    if not path.is_relative_to(bundle) or not path.is_file():
        return None
    return path


def _png_dimensions(path):
    with path.open("rb") as stream:
        header = stream.read(24)
    if (
        len(header) != 24
        or header[:8] != b"\x89PNG\r\n\x1a\n"
        or header[12:16] != b"IHDR"
    ):
        raise ValueError("Retained map is not a PNG")
    return struct.unpack(">II", header[16:24])
