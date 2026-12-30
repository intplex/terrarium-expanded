"""Verified volume operations for cave drainage."""

from __future__ import annotations

import json
import zlib
from array import array
from dataclasses import dataclass
from pathlib import Path

from visualtest.previews.bundle import (
    REGISTRY_ID,
    _finite_tree,
    _reject_constant,
    _unique_object,
    digest,
    filesystem_path,
    integer,
)

from .policy import (
    CATEGORIES,
    COLLISIONS,
    MAX_COMPRESSED_BYTES,
    MAX_DECODED_BYTES,
    UNKNOWN,
    preflight,
)


def _inside(bounds, x, z):
    return (
        bounds["minX"] <= x < bounds["maxXExclusive"]
        and bounds["minZ"] <= z < bounds["maxZExclusive"]
    )


@dataclass
class Volume:
    metadata: dict
    columns: list
    cells: array
    decoded_bytes: int = 0

    @property
    def height(self):
        return self.metadata["maxYExclusive"] - self.metadata["minY"]

    @property
    def width(self):
        b = self.metadata["observedBounds"]
        return b["maxXExclusive"] - b["minX"]

    def index(self, x, y, z):
        b = self.metadata["observedBounds"]
        if (
            not _inside(b, x, z)
            or not self.metadata["minY"] <= y < self.metadata["maxYExclusive"]
        ):
            return None
        return (
            ((z - b["minZ"]) * self.width + x - b["minX"]) * self.height
            + y
            - self.metadata["minY"]
        )

    def coordinate(self, index):
        column, y = divmod(index, self.height)
        z, x = divmod(column, self.width)
        b = self.metadata["observedBounds"]
        return x + b["minX"], y + self.metadata["minY"], z + b["minZ"]

    def cell(self, index):
        code = self.cells[index]
        return None if code == UNKNOWN else self.metadata["palette"][code]

    def column(self, index):
        return self.columns[index // self.height]


def decode_volume(document):
    """Validate runs and expand palette indexes into compact bounded arrays."""
    if (
        not isinstance(document, dict)
        or type(document.get("schemaVersion")) is not int
        or document["schemaVersion"] != 1
        or document.get("kind") != "cave-volume-v1"
        or document.get("policyVersion") != "cave-volume-v1"
    ):
        raise ValueError("Expected a cave-volume-v1 observation")
    budget = preflight(
        document.get("blockBounds"),
        document.get("haloChunks"),
        document.get("minY"),
        document.get("maxYExclusive"),
    )
    if document.get("observedBounds") != budget["observedBounds"]:
        raise ValueError("Cave observed bounds differ from the declared chunk halo")
    for name in ("tick", "gameTime"):
        integer(document.get(name), f"cave {name}", 0, (1 << 63) - 1)
    palette = document.get("palette")
    if not isinstance(palette, list) or not 1 <= len(palette) < UNKNOWN:
        raise ValueError("Cave palette must contain 1..65534 entries")
    for item in palette:
        if not isinstance(item, dict) or item.get("category") not in CATEGORIES:
            raise ValueError("Invalid cave palette category")
        if not isinstance(item.get("blockId"), str) or not REGISTRY_ID.fullmatch(
            item["blockId"]
        ):
            raise ValueError("Cave palette requires a registered block ID")
        if (
            not isinstance(item.get("state"), (str, dict))
            or len(json.dumps(item["state"])) > 8192
        ):
            raise ValueError("Invalid cave block state evidence")
        if (
            item.get("collision") not in COLLISIONS
            or type(item.get("source")) is not bool
        ):
            raise ValueError("Cave palette lacks collision/source evidence")
        integer(item.get("amount"), "cave fluid amount", 0, 8)
        if not isinstance(item.get("fluidId"), str) or not REGISTRY_ID.fullmatch(
            item["fluidId"]
        ):
            raise ValueError("Cave palette requires a registered fluid ID")
        fluid = item["fluidId"]
        if fluid == "minecraft:empty" and (item["amount"] != 0 or item["source"]):
            raise ValueError("Empty cave fluid has a source or nonzero amount")
        if item["category"] == "air" and (
            fluid != "minecraft:empty"
            or item["collision"] != "empty"
            or item["blockId"]
            not in ("minecraft:air", "minecraft:cave_air", "minecraft:void_air")
        ):
            raise ValueError(
                "Cave air category contradicts block/fluid/collision evidence"
            )
        if item["category"] == "plain-water" and (
            item["blockId"] != "minecraft:water"
            or fluid not in ("minecraft:water", "minecraft:flowing_water")
            or item["amount"] == 0
            or item["collision"] != "empty"
        ):
            raise ValueError(
                "Cave plain-water category contradicts block/fluid/collision evidence"
            )
        if item["source"] and item["amount"] != 8:
            raise ValueError("Cave source fluid must retain its full amount")
    raw_columns = document.get("columns")
    if not isinstance(raw_columns, list) or len(raw_columns) > budget["columnCount"]:
        raise ValueError("Cave volume has too many columns")
    metadata = {key: value for key, value in document.items() if key != "columns"}
    columns = [None] * budget["columnCount"]
    cells = array("H", [UNKNOWN]) * budget["voxelCount"]
    volume = Volume(metadata, columns, cells)
    last_column = -1
    for raw in raw_columns:
        if not isinstance(raw, dict):
            raise ValueError("Invalid cave column")
        x = integer(raw.get("x"), "cave column X", -(1 << 31), (1 << 31) - 1)
        z = integer(raw.get("z"), "cave column Z", -(1 << 31), (1 << 31) - 1)
        index = volume.index(x, metadata["minY"], z)
        if index is None or index // volume.height <= last_column:
            raise ValueError(
                "Cave columns must be unique, ordered and within the observed bounds"
            )
        last_column = index // volume.height
        for name in ("terrainY", "effectiveSolidTopY", "permittedWaterCeilingY"):
            integer(raw.get(name), f"cave {name}", -(1 << 31), (1 << 31) - 1)
        for name in ("mappedWaterSurfaceY", "inlandWaterY"):
            if raw.get(name) is not None:
                integer(raw[name], f"cave {name}", -(1 << 31), (1 << 31) - 1)
        for name in ("oceanMask", "inlandWaterInterior", "waterDataComplete"):
            if type(raw.get(name)) is not bool:
                raise ValueError(f"Cave column requires boolean {name}")
        if raw.get("waterBodyKind") not in ("NONE", "LAKE", "RIVER"):
            raise ValueError("Invalid cave water body kind")
        mapped = raw.get("mappedWaterSurfaceY")
        expected_ceiling = (
            mapped
            if mapped is not None
            and metadata["minY"] <= mapped < metadata["maxYExclusive"]
            else raw["effectiveSolidTopY"]
        )
        if raw["permittedWaterCeilingY"] != expected_ceiling:
            raise ValueError(
                "Cave local ceiling differs from retained mapped-water policy"
            )
        runs = raw.get("runs")
        if not isinstance(runs, list) or not 1 <= len(runs) <= volume.height:
            raise ValueError("Cave column requires bounded full-height vertical runs")
        next_y = metadata["minY"]
        for run in runs:
            if not isinstance(run, list) or len(run) != 3:
                raise ValueError("Cave runs require [minY,maxYExclusive,paletteIndex]")
            lo = integer(run[0], "cave run minimum", next_y, next_y)
            hi = integer(run[1], "cave run maximum", lo + 1, metadata["maxYExclusive"])
            code = integer(run[2], "cave palette index", 0, len(palette) - 1)
            start = index + lo - metadata["minY"]
            cells[start : start + hi - lo] = array("H", [code]) * (hi - lo)
            next_y = hi
        if next_y != metadata["maxYExclusive"]:
            raise ValueError(
                "Cave runs do not cover the complete observed vertical interval"
            )
        columns[last_column] = {
            key: value for key, value in raw.items() if key != "runs"
        }
    return volume


def load_volume(
    path, *, expected_sha256=None, expected_bounds=None, expected_tick=None
):
    """Decode exactly one bounded gzip stream, with strict JSON and run checks."""
    path = Path(path)
    if expected_sha256 is not None and digest(path) != expected_sha256:
        raise ValueError("Cave voxel compressed SHA-256 differs")
    if filesystem_path(path).stat().st_size > MAX_COMPRESSED_BYTES:
        raise ValueError("Cave compressed voxel evidence exceeds its byte budget")
    decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
    content = bytearray()
    with filesystem_path(path).open("rb") as stream:
        while data := stream.read(1024 * 1024):
            content.extend(
                decoder.decompress(data, MAX_DECODED_BYTES - len(content) + 1)
            )
            if len(content) > MAX_DECODED_BYTES or decoder.unconsumed_tail:
                raise ValueError("Cave decoded voxel evidence exceeds its byte budget")
            if decoder.unused_data:
                raise ValueError("Cave evidence must contain exactly one gzip stream")
    if not decoder.eof:
        raise ValueError("Cave voxel gzip stream is incomplete")
    document = json.loads(
        content, parse_constant=_reject_constant, object_pairs_hook=_unique_object
    )
    _finite_tree(document)
    volume = decode_volume(document)
    volume.decoded_bytes = len(content)
    if (
        expected_bounds is not None
        and volume.metadata["blockBounds"] != expected_bounds
    ):
        raise ValueError("Cave voxel interior bounds differ from the request")
    if expected_tick is not None and volume.metadata["tick"] != expected_tick:
        raise ValueError("Cave voxel tick differs from the observation receipt")
    return volume
