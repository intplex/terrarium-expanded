"""Lossless compressed planes and independently verified numeric tiles."""

from __future__ import annotations

import hashlib
import struct
import zlib
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterator

import numpy as np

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

    def read_bytes(self) -> bytes:
        """Verify exactly one gzip member before exposing any decoded data."""
        limit = self.samples * TYPES[self.metadata["type"]][0]
        with filesystem_path(self.path).open("rb") as stream:
            compressed = stream.read(limit + 65536 + 1)
        if len(compressed) > limit + 65536:
            raise ValueError("Compressed plane exceeds the bounded payload budget")
        decoder = zlib.decompressobj(wbits=31)
        try:
            decoded = decoder.decompress(compressed, limit + 1)
        except zlib.error as error:
            raise ValueError(f"Invalid gzip preview plane: {self.path.name}") from error
        if len(decoded) > limit or decoder.unconsumed_tail:
            raise ValueError("Decoded plane exceeds its declared grid")
        if decoder.unused_data:
            raise ValueError("Plane contains trailing or multiple gzip streams")
        if not decoder.eof or len(decoded) != limit:
            raise ValueError("Truncated preview plane or wrong decoded length")
        if hashlib.sha256(compressed).hexdigest() != self.metadata["sha256"]:
            raise ValueError("Compressed plane SHA-256 mismatch")
        return decoded

    def read_array(self) -> np.ndarray:
        """Return a fresh, read-only flat view in the recorded little-endian type."""
        return np.frombuffer(self.read_bytes(), dtype=TYPES[self.metadata["type"]][1])

    def iter_values(self) -> Iterator[int]:
        """Yield Python integers for scalar consumers."""
        for (value,) in struct.iter_unpack(
            TYPES[self.metadata["type"]][1], self.read_bytes()
        ):
            yield value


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


def _tile_reader(tile: VerifiedTile) -> Callable[[str], np.ndarray]:
    # A current tile has 14 base planes and at most two biome planes. Bound
    # additional historical fields too. No arrays survive verification.
    @lru_cache(maxsize=16)
    def read(name: str) -> np.ndarray:
        return tile.planes[name].read_array()

    return read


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
    tile = VerifiedTile(receipt, planes)
    read = _tile_reader(tile)
    for name, plane in planes.items():
        metadata = plane.metadata
        is_mask = metadata.get("role") == "validity"
        if is_mask:
            if metadata["type"] != "uint8" or metadata.get("codes") != {
                "0": "unobserved",
                "1": "valid",
                "2": "inapplicable",
            }:
                raise ValueError(f"Unsupported validity codes: {name}")
            maximum = 2
            expected_units = "validity-code"
        else:
            validity = metadata.get("validity")
            if (
                validity not in planes
                or planes[validity].metadata.get("role") != "validity"
            ):
                raise ValueError(f"Missing field validity mask: {name}")
            maximum = (
                2
                if name == "waterBodyKind"
                else 1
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
        values = read(name)
        if maximum is not None:
            # Only unsigned codes have a maximum. Ignore payloads under
            # unobserved/inapplicable masks but always validate the masks.
            invalid = values > maximum
            if not is_mask:
                invalid &= read(metadata["validity"]) == 1
            if np.any(invalid):
                raise ValueError(f"Invalid enum or mask value in {name}")
        if name == "biomeId":
            if np.any(
                (read(metadata["validity"]) == 1)
                & (values >= len(metadata["dictionary"]))
            ):
                raise ValueError("Surface biome dictionary index is out of range")
    _verify_statistics(tile, read)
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


def _observed_quarts(tile: VerifiedTile, observed: np.ndarray) -> int:
    """Count one biome lookup per occupied quart, including clipped edge cells."""
    xs, zs = tile_axes(tile.receipt)
    # Sample coordinates increase along each axis, so each quart occupies one
    # contiguous run. Collapse the mask over each run, even on coarse grids.
    columns = np.unique(np.asarray(xs) // 4, return_index=True)[1]
    rows = np.unique(np.asarray(zs) // 4, return_index=True)[1]
    mask = observed.reshape(len(zs), len(xs))
    by_column = np.logical_or.reduceat(mask, columns, axis=1)
    return int(np.count_nonzero(np.logical_or.reduceat(by_column, rows, axis=0)))


def _verify_statistics(
    tile: VerifiedTile, read: Callable[[str], np.ndarray] | None = None
) -> None:
    statistics = tile.receipt.get("statistics")
    if not isinstance(statistics, dict):
        raise ValueError("Missing preview statistics")
    if read is None:
        read = _tile_reader(tile)
    terrain = tile.planes["terrainY"]
    mask = read(terrain.metadata["validity"]) == 1
    valid = int(np.count_nonzero(mask))
    for key, expected in (
        ("plannedSamples", terrain.samples),
        ("validSamples", valid),
        ("missingSamples", terrain.samples - valid),
    ):
        if type(statistics.get(key)) is not int or statistics[key] != expected:
            raise ValueError(f"Incorrect preview sample count: {key}")
    if "biomeId" in tile.planes:
        plane = tile.planes["biomeId"]
        observed = read(plane.metadata["validity"]) == 1
        biome_valid = int(np.count_nonzero(observed))
        for key, expected in (
            ("biomeValidSamples", biome_valid),
            ("biomeMissingSamples", plane.samples - biome_valid),
            ("biomeQuartCellsSampled", _observed_quarts(tile, observed)),
        ):
            if key in statistics and (
                type(statistics[key]) is not int or statistics[key] != expected
            ):
                raise ValueError(f"Incorrect surface biome sample count: {key}")
        if "biomeSampleCounts" in statistics:
            recorded = statistics["biomeSampleCounts"]
            indexes, frequencies = np.unique(
                read("biomeId")[observed], return_counts=True
            )
            counts = {
                plane.metadata["dictionary"][index]: int(count)
                for index, count in zip(indexes, frequencies, strict=True)
            }
            if (
                not isinstance(recorded, dict)
                or any(type(value) is not int for value in recorded.values())
                or recorded != counts
            ):
                raise ValueError("Incorrect surface biome ID sample counts")
    for name in ("terrainY", "effectiveSolidTopY"):
        plane = tile.planes[name]
        heights = read(name)[read(plane.metadata["validity"]) == 1]
        low = int(heights.min()) if heights.size else None
        high = int(heights.max()) if heights.size else None
        if statistics.get(name) != {"min": low, "max": high}:
            raise ValueError(f"Incorrect preview height range: {name}")
    integer(statistics.get("degradedSamples"), "degradedSamples", 0, valid)
    required_support = (
        "waterDataComplete",
        "inlandWaterEnabled",
        "sourceWaterDataAvailable",
        "sourceWaterPixelKnown",
    )
    if set(required_support) <= tile.planes.keys():
        water_complete, water_enabled, available, known = (
            read(name) for name in required_support
        )
        complete = np.count_nonzero(mask & (water_complete == 1))
        enabled_mask = mask & (water_enabled == 1)
        enabled = np.count_nonzero(enabled_mask)
        degraded = np.count_nonzero(
            enabled_mask & ((water_complete == 0) | (available == 0) | (known == 0))
        )
        for key, expected in (
            ("degradedSamples", degraded),
            ("waterDataCompleteSamples", complete),
            ("inlandWaterEnabledSamples", enabled),
        ):
            if type(statistics.get(key)) is not int or statistics[key] != expected:
                raise ValueError(f"Incorrect source completeness count: {key}")
