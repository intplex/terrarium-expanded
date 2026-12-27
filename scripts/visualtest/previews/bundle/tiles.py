"""Lossless compressed planes and independently verified numeric tiles."""

from __future__ import annotations

import hashlib
import struct
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

from visualtest.runtime.files import (
    entry,
    filesystem_path,
    integer,
    read_json,
    verify_reference,
)

from .constants import BASE_FIELDS, REGISTRY_ID, TYPES
from .grid import tile_axes, tile_grid


@dataclass(frozen=True)
class VerifiedPlane:
    path: Path
    metadata: dict[str, Any]
    samples: int

    def iter_values(self) -> Iterator[int]:
        """Read one gzip stream with bounded output, exact length and CRC checks."""
        size, format_string = TYPES[self.metadata["type"]]
        limit = self.samples * size
        total = 0
        checksum = hashlib.sha256()
        decoder = zlib.decompressobj(wbits=31)
        pending = b""
        try:
            with filesystem_path(self.path).open("rb") as stream:
                for chunk in iter(lambda: stream.read(65536), b""):
                    checksum.update(chunk)
                    decoded = decoder.decompress(chunk, limit - total + 1)
                    total += len(decoded)
                    if total > limit or decoder.unconsumed_tail:
                        raise ValueError("Decoded plane exceeds its declared grid")
                    pending += decoded
                    complete = len(pending) // size * size
                    for (value,) in struct.iter_unpack(
                        format_string, pending[:complete]
                    ):
                        yield value
                    pending = pending[complete:]
                    if decoder.unused_data:
                        raise ValueError(
                            "Plane contains trailing or multiple gzip streams"
                        )
            if not decoder.eof or pending or total != limit:
                raise ValueError("Truncated preview plane or wrong decoded length")
            if checksum.hexdigest() != self.metadata["sha256"]:
                raise ValueError("Compressed plane SHA-256 mismatch")
        except zlib.error as error:
            raise ValueError(f"Invalid gzip preview plane: {self.path.name}") from error


@dataclass(frozen=True)
class VerifiedTile:
    receipt: dict[str, Any]
    planes: dict[str, VerifiedPlane]
    # Present only after the worker's effective-settings receipt is verified.
    settings: dict[str, Any] | None = None
    quality: dict[str, Any] | None = None

    def effective_settings(self) -> dict[str, Any]:
        """Require the verified worker settings before interpreting model values."""
        if self.settings is None:
            raise ValueError("Tile has no verified effective settings")
        return self.settings

    def sample_coordinates(self) -> Iterator[tuple[int, int]]:
        xs, zs = tile_axes(self.receipt)
        for z in zs:
            for x in xs:
                yield x, z


def verify_tile(root: Path, reference: object) -> VerifiedTile:
    receipt = read_json(verify_reference(root, reference))
    entry(receipt, "preview-tile")
    if receipt.get("status") != "complete":
        raise ValueError("Tile is not complete")
    tile_grid(receipt)
    grid = receipt["grid"]
    width, height = grid["width"], grid["height"]
    samples = width * height
    fields = receipt.get("fields")
    if not isinstance(fields, dict) or not BASE_FIELDS.keys() <= fields.keys():
        raise ValueError("Preview tile is missing required base fields")
    if ("biomeId" in fields) != ("biomeIdValid" in fields):
        raise ValueError("Surface biome IDs require biomeId and biomeIdValid together")
    if "biomeId" in fields:
        _verify_biome_metadata(fields)
        policy = receipt.get("biomeSampling")
        if (
            not isinstance(policy, dict)
            or any(
                policy.get(key) != expected
                for key, expected in (
                    ("label", "Surface biome source"),
                    ("policy", "surface-only-quart-v1"),
                    ("quartCoordinates", "floorDiv(sampleX,4), floorDiv(sampleZ,4)"),
                    (
                        "sourceBlockCoordinates",
                        "QuartPos.toBlock(quartX), QuartPos.toBlock(quartZ)",
                    ),
                )
            )
            or type(policy.get("quartY")) is not int
            or policy["quartY"] != 0
            or policy.get("undergroundDelegate") is not False
        ):
            raise ValueError("Unsupported surface biome sampling policy")
    planes = {}
    used_paths = set()
    for name, metadata in fields.items():
        if not isinstance(metadata, dict) or metadata.get("type") not in TYPES:
            raise ValueError(f"Unsupported plane metadata: {name}")
        if name in BASE_FIELDS and metadata["type"] != BASE_FIELDS[name]:
            raise ValueError(f"Wrong primitive type: {name}")
        if metadata.get("shape") != [height, width] or any(
            type(value) is not int for value in metadata.get("shape", [])
        ):
            raise ValueError(f"Wrong plane shape: {name}")
        expected_bytes = samples * TYPES[metadata["type"]][0]
        if (
            type(metadata.get("decodedLength")) is not int
            or metadata["decodedLength"] != expected_bytes
        ):
            raise ValueError(f"Wrong decoded length: {name}")
        path = verify_reference(root, metadata)
        if path in used_paths:
            raise ValueError("Different planes must not alias one payload")
        used_paths.add(path)
        if filesystem_path(path).stat().st_size > expected_bytes + 65536:
            raise ValueError("Compressed plane exceeds the bounded payload budget")
        planes[name] = VerifiedPlane(path, metadata, samples)
    for name, plane in planes.items():
        metadata = plane.metadata
        if metadata.get("role") == "validity":
            if metadata["type"] != "uint8" or metadata.get("codes") != {
                "0": "unobserved",
                "1": "valid",
                "2": "inapplicable",
            }:
                raise ValueError(f"Unsupported validity codes: {name}")
            allowed = {0, 1, 2}
            expected_units = "validity-code"
        else:
            validity = metadata.get("validity")
            if (
                validity not in planes
                or planes[validity].metadata.get("role") != "validity"
            ):
                raise ValueError(f"Missing field validity mask: {name}")
            allowed = (
                {0, 1, 2}
                if name == "waterBodyKind"
                else {0, 1}
                if metadata["type"] == "uint8"
                else None
            )
            expected_units = (
                "registry-id-index"
                if name == "biomeId"
                else (
                    "block-y"
                    if metadata["type"] == "int32"
                    else "enum"
                    if name == "waterBodyKind"
                    else "boolean"
                )
            )
        if metadata.get("units") != expected_units:
            raise ValueError(f"Unsupported plane units: {name}")
        if name == "waterBodyKind" and metadata.get("codes") != {
            "0": "NONE",
            "1": "LAKE",
            "2": "RIVER",
        }:
            raise ValueError("Unsupported waterBodyKind code table")
        values = plane.iter_values()
        codes = (
            planes[metadata["validity"]].iter_values()
            if metadata.get("role") != "validity"
            else (1 for _ in range(samples))
        )
        for value, code in zip(values, codes, strict=True):
            if code == 1 and allowed is not None and value not in allowed:
                raise ValueError(f"Invalid enum or mask value in {name}")
            if name == "biomeId" and code == 1 and value >= len(metadata["dictionary"]):
                raise ValueError("Surface biome dictionary index is out of range")
    tile = VerifiedTile(receipt, planes)
    _verify_statistics(tile)
    return tile


def _verify_biome_metadata(fields: dict[str, Any]) -> None:
    metadata = fields["biomeId"]
    validity = fields["biomeIdValid"]
    if (
        not isinstance(metadata, dict)
        or metadata.get("type") != "uint32"
        or metadata.get("validity") != "biomeIdValid"
        or metadata.get("role") is not None
        or not isinstance(validity, dict)
        or validity.get("type") != "uint8"
        or validity.get("role") != "validity"
    ):
        raise ValueError("Surface biome IDs require uint32 indexes and biomeIdValid")
    dictionary = metadata.get("dictionary")
    if (
        not isinstance(dictionary, list)
        or len(dictionary) > 512 * 512
        or any(
            not isinstance(value, str) or not REGISTRY_ID.fullmatch(value)
            for value in dictionary
        )
        or len(set(dictionary)) != len(dictionary)
    ):
        raise ValueError(
            "Surface biome dictionary must contain unique fully qualified registry IDs"
        )


def _verify_statistics(tile: VerifiedTile) -> None:
    statistics = tile.receipt.get("statistics")
    if not isinstance(statistics, dict):
        raise ValueError("Missing preview statistics")
    terrain = tile.planes["terrainY"]
    mask = tile.planes[terrain.metadata["validity"]]
    valid = sum(value == 1 for value in mask.iter_values())
    for key, expected in (
        ("plannedSamples", terrain.samples),
        ("validSamples", valid),
        ("missingSamples", terrain.samples - valid),
    ):
        if type(statistics.get(key)) is not int or statistics[key] != expected:
            raise ValueError(f"Incorrect preview sample count: {key}")
    if "biomeId" in tile.planes:
        plane = tile.planes["biomeId"]
        counts = {}
        quart_cells = set()
        for value, code, (x, z) in zip(
            plane.iter_values(),
            tile.planes[plane.metadata["validity"]].iter_values(),
            tile.sample_coordinates(),
            strict=True,
        ):
            if code == 1:
                identifier = plane.metadata["dictionary"][value]
                counts[identifier] = counts.get(identifier, 0) + 1
                quart_cells.add((x // 4, z // 4))
        biome_valid = sum(counts.values())
        for key, expected in (
            ("biomeValidSamples", biome_valid),
            ("biomeMissingSamples", plane.samples - biome_valid),
            ("biomeQuartCellsSampled", len(quart_cells)),
        ):
            if key in statistics and (
                type(statistics[key]) is not int or statistics[key] != expected
            ):
                raise ValueError(f"Incorrect surface biome sample count: {key}")
        if "biomeSampleCounts" in statistics:
            recorded = statistics["biomeSampleCounts"]
            if (
                not isinstance(recorded, dict)
                or any(type(value) is not int for value in recorded.values())
                or recorded != counts
            ):
                raise ValueError("Incorrect surface biome ID sample counts")
    for name in ("terrainY", "effectiveSolidTopY"):
        plane = tile.planes[name]
        observed = (
            value
            for value, code in zip(
                plane.iter_values(),
                tile.planes[plane.metadata["validity"]].iter_values(),
                strict=True,
            )
            if code == 1
        )
        low = high = None
        for value in observed:
            low = value if low is None else min(low, value)
            high = value if high is None else max(high, value)
        if statistics.get(name) != {"min": low, "max": high}:
            raise ValueError(f"Incorrect preview height range: {name}")
    integer(statistics.get("degradedSamples"), "degradedSamples", 0, valid)
    complete = enabled = degraded = 0
    required_support = (
        "waterDataComplete",
        "inlandWaterEnabled",
        "sourceWaterDataAvailable",
        "sourceWaterPixelKnown",
    )
    if set(required_support) <= tile.planes.keys():
        rows = zip(
            mask.iter_values(),
            *(tile.planes[name].iter_values() for name in required_support),
            strict=True,
        )
        for code, water_complete, water_enabled, available, known in rows:
            if code != 1:
                continue
            complete += water_complete == 1
            enabled += water_enabled == 1
            degraded += water_enabled == 1 and (
                water_complete == 0 or available == 0 or known == 0
            )
        for key, expected in (
            ("degradedSamples", degraded),
            ("waterDataCompleteSamples", complete),
            ("inlandWaterEnabledSamples", enabled),
        ):
            if type(statistics.get(key)) is not int or statistics[key] != expected:
                raise ValueError(f"Incorrect source completeness count: {key}")
