"""Bounded, lossless preview v1 reader shared by the CLI and map renderers.

No reader starts a producer. Files are checked against immutable receipts before
they are offered to a layer; gzip decoding never exceeds the declared grid.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import struct
from typing import Any, Iterator
import zlib

BOUND_KEYS = ("minX", "minZ", "maxXExclusive", "maxZExclusive")
SPACINGS = (1, 2, 4, 8, 16, 32, 64)
SHA256 = re.compile(r"[0-9a-f]{64}\Z")
TYPES = {"int32": (4, "<i"), "uint32": (4, "<I"), "uint8": (1, "<B")}
REGISTRY_ID = re.compile(r"[a-z0-9_.-]+:[a-z0-9/._-]+\Z")
BASE_FIELDS = {
    "terrainY": "int32",
    "effectiveSolidTopY": "int32",
    "oceanMask": "uint8",
    "inlandWaterInterior": "uint8",
    "waterBodyKind": "uint8",
    "inlandWaterY": "int32",
    "mappedWaterSurfaceY": "int32",
    "waterDataComplete": "uint8",
    "inlandWaterEnabled": "uint8",
}


def filesystem_path(path: Path | str) -> Path:
    """Use Windows extended paths for I/O without changing bundle references.

    Keep logical Paths in records and containment checks. Add this prefix only
    at filesystem calls so long Java-produced paths also work when Windows has
    not enabled legacy MAX_PATH opt-out for the Python process.
    """
    path = Path(path)
    if os.name != "nt":
        return path
    value = os.path.abspath(path)
    if value.startswith("\\\\?\\"):
        return Path(value)
    if value.startswith("\\\\"):
        return Path("\\\\?\\UNC\\" + value[2:])
    return Path("\\\\?\\" + value)


def _logical_path(path: Path) -> Path:
    value = str(path)
    if os.name == "nt":
        if value.startswith("\\\\?\\UNC\\"):
            value = "\\\\" + value[8:]
        elif value.startswith("\\\\?\\"):
            value = value[4:]
    return Path(value)


def _resolved_path(path: Path, *, strict=True) -> Path:
    return _logical_path(filesystem_path(path).resolve(strict=strict))


def _reject_constant(value):
    raise ValueError(f"Nonfinite JSON number: {value}")


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def _finite_tree(value):
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("Preview JSON contains a nonfinite number")
    if isinstance(value, dict):
        for child in value.values():
            _finite_tree(child)
    elif isinstance(value, list):
        for child in value:
            _finite_tree(child)


def read_json(path: Path, max_bytes: int = 4 * 1024 * 1024) -> dict[str, Any]:
    file_path = filesystem_path(path)
    if file_path.stat().st_size > max_bytes:
        raise ValueError(f"Preview JSON exceeds {max_bytes} bytes: {path}")
    value = json.loads(
        file_path.read_text(encoding="utf-8-sig"),
        parse_constant=_reject_constant,
        object_pairs_hook=_unique_object,
    )
    if not isinstance(value, dict):
        raise ValueError(f"Preview entry point must be an object: {path}")
    _finite_tree(value)
    return value


def entry(document: dict[str, Any], kind: str) -> None:
    if (
        type(document.get("schemaVersion")) is not int
        or document["schemaVersion"] != 1
        or document.get("kind") != kind
        or not isinstance(document.get("id"), str)
        or not document["id"]
        or len(document["id"]) > 128
    ):
        raise ValueError(f"Expected version 1 {kind} with a stable id")


def integer(value, label: str, minimum: int, maximum: int) -> int:
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f"{label} must be an integer in {minimum}..{maximum}")
    return value


def block_bounds(value: object, *, max_extent: int = 512) -> dict[str, int]:
    if not isinstance(value, dict) or set(value) != set(BOUND_KEYS):
        raise ValueError("Bounds require minX,minZ,maxXExclusive,maxZExclusive")
    for key in BOUND_KEYS:
        integer(value[key], key, -(1 << 31), (1 << 31) - 1)
    for axis in ("X", "Z"):
        extent = value[f"max{axis}Exclusive"] - value[f"min{axis}"]
        if not 1 <= extent <= max_extent:
            raise ValueError(
                f"Preview bounds must span 1..{max_extent} blocks per axis"
            )
    return dict(value)


MAX_REGIONAL_SAMPLES = 16_777_216


def regional_bounds(value: object) -> dict[str, int]:
    return block_bounds(value, max_extent=(1 << 31) - 1)


def _sample_range(lower, upper, spacing, count, owner_lower, owner_upper):
    """Locate owner samples without allocating an axis-sized coordinate list."""

    def first_at_least(value):
        lo, hi = 0, count
        while lo < hi:
            middle = (lo + hi) // 2
            coordinate = min(upper - 1, lower + middle * spacing + spacing // 2)
            if coordinate < value:
                lo = middle + 1
            else:
                hi = middle
        return lo

    return first_at_least(owner_lower), first_at_least(owner_upper)


def tile_grid(
    receipt: dict[str, Any],
) -> tuple[dict[str, int], dict[str, int], dict[str, int]]:
    """Validate a retained tile's local shape and optional regional ownership."""
    bounds = block_bounds(receipt.get("blockBounds"))
    grid = receipt.get("grid")
    if (
        not isinstance(grid, dict)
        or type(grid.get("blocksPerPixel")) is not int
        or grid["blocksPerPixel"] not in SPACINGS
    ):
        raise ValueError("Unsupported preview sample spacing")
    spacing = grid["blocksPerPixel"]
    has_global = "globalGrid" in receipt
    if has_global != ("sampleWindow" in receipt):
        raise ValueError("Regional tiles require globalGrid and sampleWindow together")
    if has_global:
        global_grid = receipt["globalGrid"]
        if not isinstance(global_grid, dict):
            raise ValueError("Regional globalGrid must be an object")
        anchor = regional_bounds(global_grid.get("blockBounds"))
        width = (anchor["maxXExclusive"] - anchor["minX"] + spacing - 1) // spacing
        height = (anchor["maxZExclusive"] - anchor["minZ"] + spacing - 1) // spacing
        if (
            type(global_grid.get("blocksPerPixel")) is not int
            or global_grid["blocksPerPixel"] != spacing
            or type(global_grid.get("width")) is not int
            or global_grid["width"] != width
            or type(global_grid.get("height")) is not int
            or global_grid["height"] != height
            or width * height > MAX_REGIONAL_SAMPLES
        ):
            raise ValueError(
                "Regional global grid dimensions or spacing are inconsistent"
            )
        window = receipt["sampleWindow"]
        keys = {"minColumn", "maxColumnExclusive", "minRow", "maxRowExclusive"}
        if not isinstance(window, dict) or set(window) != keys:
            raise ValueError(
                "Regional sampleWindow requires global row and column ranges"
            )
        for axis, count, lo_key, hi_key in (
            ("X", width, "minColumn", "maxColumnExclusive"),
            ("Z", height, "minRow", "maxRowExclusive"),
        ):
            lo, hi = bounds[f"min{axis}"], bounds[f"max{axis}Exclusive"]
            lower, upper = anchor[f"min{axis}"], anchor[f"max{axis}Exclusive"]
            if lo < lower or hi > upper:
                raise ValueError("Regional owner bounds extend outside the global grid")
            start, stop = _sample_range(lower, upper, spacing, count, lo, hi)
            if (
                type(window[lo_key]) is not int
                or type(window[hi_key]) is not int
                or window[lo_key] != start
                or window[hi_key] != stop
                or start == stop
            ):
                raise ValueError(
                    "Regional sample window differs from its physical owner bounds"
                )
        width = window["maxColumnExclusive"] - window["minColumn"]
        height = window["maxRowExclusive"] - window["minRow"]
    else:
        anchor = bounds
        width = (bounds["maxXExclusive"] - bounds["minX"] + spacing - 1) // spacing
        height = (bounds["maxZExclusive"] - bounds["minZ"] + spacing - 1) // spacing
        window = dict(
            minColumn=0, maxColumnExclusive=width, minRow=0, maxRowExclusive=height
        )
    if (
        type(grid.get("width")) is not int
        or grid["width"] != width
        or type(grid.get("height")) is not int
        or grid["height"] != height
    ):
        raise ValueError("Tile shape disagrees with bounds and sample spacing")
    if (
        type(grid.get("anchorX")) is not int
        or grid["anchorX"] != anchor["minX"]
        or type(grid.get("anchorZ")) is not int
        or grid["anchorZ"] != anchor["minZ"]
        or grid.get("sampleRule") != "clamped-cell-centre-v1"
        or grid.get("rowOrder") != "z-south-x-east"
    ):
        raise ValueError("Unsupported or inconsistent preview coordinate metadata")
    return bounds, anchor, window


def tile_axes(receipt: dict[str, Any]) -> tuple[list[int], list[int]]:
    _, anchor, window = tile_grid(receipt)
    spacing = receipt["grid"]["blocksPerPixel"]
    axes = [
        [
            min(
                anchor[f"max{axis}Exclusive"] - 1,
                anchor[f"min{axis}"] + i * spacing + spacing // 2,
            )
            for i in range(window[start], window[stop])
        ]
        for axis, start, stop in (
            ("X", "minColumn", "maxColumnExclusive"),
            ("Z", "minRow", "maxRowExclusive"),
        )
    ]
    return axes[0], axes[1]


def bundle_path(root: Path, relative: object) -> Path:
    if not isinstance(relative, str) or not relative or "\\" in relative:
        raise ValueError("Bundle paths must be nonempty relative POSIX paths")
    pure = PurePosixPath(relative)
    if pure.is_absolute() or any(part in (".", "..") for part in relative.split("/")):
        raise ValueError(f"Unsafe bundle path: {relative}")
    if ":" in relative or "//" in relative:
        raise ValueError(f"Unsafe bundle path: {relative}")
    base = _resolved_path(root)
    path = root.joinpath(*pure.parts)
    # Reject redirected components, including links which still point inside.
    current = root
    for part in pure.parts:
        current = current / part
        if filesystem_path(current).is_symlink():
            raise ValueError(f"Redirected bundle path: {relative}")
    resolved = _resolved_path(path)
    if not resolved.is_relative_to(base) or not filesystem_path(resolved).is_file():
        raise ValueError(f"Bundle path is not a regular contained file: {relative}")
    return resolved


def digest(path: Path) -> str:
    result = hashlib.sha256()
    with filesystem_path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(65536), b""):
            result.update(chunk)
    return result.hexdigest()


def verify_reference(root: Path, reference: object) -> Path:
    if not isinstance(reference, dict) or not SHA256.fullmatch(
        str(reference.get("sha256", ""))
    ):
        raise ValueError("File reference requires a lowercase SHA-256")
    path = bundle_path(root, reference.get("path"))
    if digest(path) != reference["sha256"]:
        raise ValueError(f"SHA-256 mismatch: {reference['path']}")
    return path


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
                else {0, 1} if metadata["type"] == "uint8" else None
            )
            expected_units = (
                "registry-id-index"
                if name == "biomeId"
                else (
                    "block-y"
                    if metadata["type"] == "int32"
                    else "enum" if name == "waterBodyKind" else "boolean"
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


def _verify_effective_settings(settings: dict[str, Any], scenario: dict[str, Any]) -> None:
    """Effective receipts spell out defaults; omitted values are unavailable."""
    integer(settings.get("zoom"), "effective zoom", 8, 12)
    for name, expected in (("min_y", -64), ("height", 384), ("max_terrain_y", 319)):
        if type(settings.get(name)) is not int or settings[name] != expected:
            raise ValueError(f"Unsupported or missing effective {name}")
    mountain = integer(
        settings.get("max_mountain_y"), "effective max_mountain_y", 2, 319
    )
    requested_mountain = integer(
        settings.get("requested_max_mountain_y"), "requested_max_mountain_y", 2, 2031
    )
    if mountain != min(requested_mountain, 319):
        raise ValueError("Effective mountain height does not match the dimension cap")
    floor = integer(
        settings.get("ocean_floor_y"), "effective ocean_floor_y", 0, mountain - 2
    )
    integer(settings.get("sea_level"), "effective sea_level", floor + 1, mountain - 1)
    if (
        settings.get("noise_settings") != "terrarium_expanded:earth_overworld"
        or settings.get("dimension_type") != "minecraft:overworld"
    ):
        raise ValueError("Unsupported or missing effective noise settings/dimension")
    requested_integration = settings.get("requested_biome_integration")
    if (
        requested_integration not in ("auto", "vanilla")
        or settings.get("biome_integration") != "vanilla"
    ):
        raise ValueError("Unsupported or missing effective biome integration")
    scenario_settings = scenario.get("settings")
    if requested_integration == "auto" and (
        not isinstance(scenario_settings, dict)
        or scenario_settings.get("base") != "bundled"
    ):
        raise ValueError(
            "Automatic preview integration is supported only for bundled scenarios"
        )
    modes = (
        "even_scale",
        "sea_level_detail",
        "high_elevation_detail",
        "compressed_middle_heights",
    )
    for name in ("below_sea_height_mode", "above_sea_height_mode"):
        if settings.get(name) not in modes:
            raise ValueError(f"Unsupported or missing effective {name}")
    for name in (
        "terrain_base_url",
        "biomes_base_url",
        "surface_water_base_url",
        "coastline_base_url",
    ):
        if not isinstance(settings.get(name), str) or not settings[name].strip():
            raise ValueError(f"Missing effective {name}")
    if settings.get("terrain_fixes") not in ("none", "isolated_columns"):
        raise ValueError("Unsupported or missing effective terrain_fixes")
    for name in ("world_border", "generate_structures"):
        if type(settings.get(name)) is not bool:
            raise ValueError(f"Missing effective boolean {name}")
    for name, limit in (("spawn_latitude", 85.0511287798066), ("spawn_longitude", 180)):
        value = settings.get(name)
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or not -limit <= value <= limit
        ):
            raise ValueError(f"Invalid or missing effective {name}")
    generation = settings.get("generation")
    if not isinstance(generation, dict) or any(
        type(generation.get(name)) is not bool
        for name in (
            "caves",
            "canyons",
            "extra_underground",
            "aquifers",
            "lava_aquifers",
            "villages",
        )
    ):
        raise ValueError("Effective generation settings require all six booleans")
    water = settings.get("inland_water")
    if not isinstance(water, dict) or any(
        type(water.get(name)) is not bool
        for name in ("enabled", "water_suppression", "water_infill")
    ):
        raise ValueError("Effective inland_water settings require all three booleans")
    integer(
        water.get("min_water_months"), "effective inland_water.min_water_months", 1, 12
    )


def verify_worker_result(
    root: Path, request: dict[str, Any],
) -> tuple[dict[str, Any], VerifiedTile]:
    entry(request, "preview-request")
    if (
        type(request.get("blocksPerPixel")) is not int
        or request["blocksPerPixel"] not in SPACINGS
        or not SHA256.fullmatch(str(request.get("scenarioSha256", "")))
        or not isinstance(request.get("codeIdentity"), dict)
    ):
        raise ValueError("Malformed frozen preview request")
    layers = request.get("layers")
    if "layers" in request and (
        not isinstance(layers, list)
        or any(not isinstance(layer, str) or not layer for layer in layers)
        or len(set(layers)) != len(layers)
    ):
        raise ValueError("Frozen preview layers must be distinct nonempty names")
    if request.get("blockBounds") is not None:
        block_bounds(request["blockBounds"])
    if "sourceProvenance" in request and type(request["sourceProvenance"]) is not bool:
        raise ValueError("sourceProvenance must be a boolean")
    if not request.get("sourceProvenance", False) and "provenanceSampling" in request:
        raise ValueError("Replay grid requires explicit source provenance")
    result = read_json(bundle_path(root, "worker-result.json"))
    entry(result, "preview-worker-result")
    if result["id"] != request["id"] or result.get("status") != "complete":
        raise ValueError(
            f"Preview worker did not complete: {result.get('error', result.get('status'))}"
        )
    tile = verify_tile(root, result.get("tile"))
    if layers is not None and ("biomeId" in tile.planes) != ("biomes" in layers):
        raise ValueError("Worker surface biome fields differ from the frozen layers")
    if layers is not None and "biomes" in layers:
        components = result.get("components")
        if (
            not isinstance(components, dict)
            or components.get("surfaceBiomes") != "complete"
        ):
            raise ValueError("Requested surface biome component did not complete")
    if tile.receipt["grid"]["blocksPerPixel"] != request["blocksPerPixel"]:
        raise ValueError("Worker sampling differs from the frozen request")
    if (
        request.get("blockBounds") is not None
        and tile.receipt["blockBounds"] != request["blockBounds"]
    ):
        raise ValueError("Worker bounds differ from the frozen request")
    if any(
        tile.receipt.get(key) != request.get(key)
        for key in ("globalGrid", "sampleWindow")
    ):
        raise ValueError("Worker global sampling differs from the frozen request")
    inputs = result.get("inputs")
    if (
        not isinstance(inputs, dict)
        or not {"scenario", "preset", "effectiveSettings", "inventory"} <= inputs.keys()
    ):
        raise ValueError("Worker did not retain required input identities")
    for reference in inputs.values():
        verify_reference(root, reference)
    if inputs["scenario"]["sha256"] != request["scenarioSha256"]:
        raise ValueError("Worker scenario differs from the frozen request")
    effective = read_json(verify_reference(root, inputs["effectiveSettings"]))
    entry(effective, "preview-effective-settings")
    if effective["id"] != request["id"]:
        raise ValueError("Effective settings belong to another preview")
    scenario = read_json(verify_reference(root, inputs["scenario"]))
    if not isinstance(effective.get("settings"), dict) or effective["settings"].get(
        "seed"
    ) != scenario.get("seed"):
        raise ValueError("Effective seed differs from the original scenario")
    _verify_effective_settings(effective["settings"], scenario)
    if "inventory" in inputs:
        inventory = read_json(verify_reference(root, inputs["inventory"]))
        entry(inventory, "preview-input-inventory")
        if inventory["id"] != request["id"] or inventory.get(
            "codeIdentity"
        ) != request.get("codeIdentity"):
            raise ValueError("Worker inventory differs from the frozen request")
        if layers is not None and "biomes" in layers:
            identity = inventory.get("surfaceBiomes")
            if not isinstance(identity, dict) or any(
                not isinstance(identity.get(key), str)
                or not SHA256.fullmatch(identity[key])
                for key in ("registrySha256", "resolvedMappingsSha256")
            ):
                raise ValueError("Missing surface biome registry and mapping identity")
        for key in ("resources", "retainedRuntimeInputs"):
            if not isinstance(inventory.get(key), list):
                raise ValueError(f"Missing worker input inventory: {key}")
            for reference in inventory[key]:
                path = verify_reference(root, reference)
                if "bytes" in reference and (
                    type(reference["bytes"]) is not int
                    or reference["bytes"] != filesystem_path(path).stat().st_size
                ):
                    raise ValueError("Input inventory retained length mismatch")
    from source_quality import verify_quality

    quality = verify_quality(root, tile, request)
    if (
        quality is not None
        and inventory.get("sourceQuality") != tile.receipt["sourceQuality"]
    ):
        raise ValueError("Input inventory and tile point to different source evidence")
    if quality is not None and request.get("sourceProvenance", False):
        if (
            result.get("components", {}).get("sourceProvenance")
            != quality["provenance"]["status"]
        ):
            raise ValueError("Replay component differs from recorded outcomes")
    if (
        result.get("statistics") is not None
        and result["statistics"] != tile.receipt["statistics"]
    ):
        raise ValueError("Worker and tile statistics differ")
    wall = result.get("wallTimeSeconds")
    if (
        isinstance(wall, bool)
        or not isinstance(wall, (int, float))
        or not math.isfinite(wall)
        or wall < 0
    ):
        raise ValueError("Worker wall time must be a finite nonnegative number")
    return result, VerifiedTile(
        tile.receipt, tile.planes, effective["settings"], quality
    )


def read_preview(root: Path) -> tuple[dict[str, Any], VerifiedTile]:
    """Load only a published, independently verified single-tile preview."""
    root = _resolved_path(Path(root))
    index = read_json(bundle_path(root, "preview.json"))
    entry(index, "preview")
    if (
        index.get("status") != "complete"
        or not isinstance(index.get("tiles"), list)
        or len(index["tiles"]) != 1
    ):
        raise ValueError("Preview is not a complete single-tile bundle")
    plan = read_json(verify_reference(root, index.get("plan")))
    entry(plan, "preview-plan")
    if plan["id"] != index["id"]:
        raise ValueError("Preview and plan IDs differ")
    request = read_json(verify_reference(root, plan.get("request")))
    entry(request, "preview-request")
    if request["id"] != plan["id"]:
        raise ValueError("Request and plan IDs differ")
    if verify_reference(root, index.get("workerResult")) != bundle_path(
        root, "worker-result.json"
    ):
        raise ValueError("Preview index points to a different worker receipt")
    result, tile = verify_worker_result(root, request)
    if index["tiles"] != [result["tile"]] or index.get("inputs") != result["inputs"]:
        raise ValueError("Preview index differs from verified worker receipts")
    scenario = read_json(verify_reference(root, plan.get("scenario")))
    if (
        plan["scenario"]["sha256"] != request["scenarioSha256"]
        or index.get("seed") != scenario.get("seed")
        or plan.get("seed") != scenario.get("seed")
    ):
        raise ValueError("Preview seed or scenario differs from the frozen plan")
    for key in ("blockBounds", "grid", "statistics"):
        if index.get(key) != tile.receipt[key]:
            raise ValueError(f"Preview index has inconsistent {key}")
    if (
        plan.get("blocksPerPixel") != request["blocksPerPixel"]
        or plan.get("requestedBounds") != request.get("blockBounds")
        or plan.get("codeIdentity") != request.get("codeIdentity")
        or ("layers" in request and plan.get("layers") != request["layers"])
        or plan.get("sourceProvenance") != request.get("sourceProvenance")
        or plan.get("provenanceSampling") != request.get("provenanceSampling")
        or plan.get("replayBoundsSource") != request.get("replayBoundsSource")
        or plan.get("renderOptions") != request.get("renderOptions")
        or index.get("renderOptions") != request.get("renderOptions")
    ):
        raise ValueError("Preview plan differs from the frozen request")
    return index, tile


def read_regional_preview(root: Path) -> tuple[dict[str, Any], list[VerifiedTile]]:
    """Verify a published regional index, preserving absent coverage as gaps.

    Receipt and payload references inside each attempt are relative to that
    immutable attempt directory. Index references are relative to the region.
    """
    from survey_plan import plan_document_digest

    root = _resolved_path(Path(root))
    index_path = bundle_path(root, "preview.json")
    frozen_index = digest(index_path)
    index = read_json(index_path)
    entry(index, "preview-regional")
    if index.get("status") not in ("complete", "partial"):
        raise ValueError("Regional preview has no published coverage")
    plan = read_json(verify_reference(root, index.get("plan")))
    entry(plan, "preview-regional-plan")
    if plan["id"] != index["id"] or plan.get("planDigest") != plan_document_digest(
        plan
    ):
        raise ValueError("Regional preview plan identity differs")
    if "renderOptions" in plan and index.get("renderOptions") != plan["renderOptions"]:
        raise ValueError("Regional rendering differs from the frozen plan")
    verify_reference(root, plan.get("originalScenario"))
    resources = plan.get("resources")
    if not isinstance(resources, list) or len(resources) > 4096:
        raise ValueError("Regional plan has no bounded archived resource inventory")
    for reference in resources:
        verify_reference(root, reference)
    bounds = regional_bounds(plan.get("blockBounds"))
    global_grid = plan.get("globalGrid")
    if not isinstance(global_grid, dict) or global_grid.get("blockBounds") != bounds:
        raise ValueError("Regional plan has an inconsistent global grid")
    spacing = integer(plan.get("blocksPerPixel"), "regional spacing", 1, 64)
    if spacing not in SPACINGS:
        raise ValueError("Unsupported regional sample spacing")
    width = (bounds["maxXExclusive"] - bounds["minX"] + spacing - 1) // spacing
    height = (bounds["maxZExclusive"] - bounds["minZ"] + spacing - 1) // spacing
    if (
        any(
            type(global_grid.get(key)) is not int or global_grid[key] != value
            for key, value in (
                ("width", width),
                ("height", height),
                ("blocksPerPixel", spacing),
            )
        )
        or width * height > MAX_REGIONAL_SAMPLES
        or plan.get("grid") != global_grid
    ):
        raise ValueError("Regional plan grid dimensions differ from its bounds")
    scenario_ref = plan.get("scenario")
    scenario = read_json(verify_reference(root, scenario_ref))
    if scenario.get("seed") != plan.get("seed"):
        raise ValueError("Regional plan seed differs from the scenario")
    for key in ("blockBounds", "grid", "globalGrid", "seed"):
        if index.get(key) != plan.get(key):
            raise ValueError(f"Regional preview index has inconsistent {key}")
    planned = plan.get("tiles")
    references = index.get("tiles")
    if (
        not isinstance(planned, list)
        or not 1 <= len(planned) <= 4096
        or not isinstance(references, list)
        or len(references) > len(planned)
        or any(
            not isinstance(tile, dict) or not isinstance(tile.get("id"), str)
            for tile in planned
        )
    ):
        raise ValueError("Invalid regional tile inventory")
    by_id = {tile["id"]: tile for tile in planned}
    if len(by_id) != len(planned):
        raise ValueError("Duplicate planned regional tile ID")
    # Validate owners even when their payloads have not been sampled yet.
    occupied = bytearray(width * height)
    for tile in planned:
        window = tile.get("sampleWindow")
        if not isinstance(window, dict) or any(
            type(window.get(key)) is not int
            for key in ("minColumn", "maxColumnExclusive", "minRow", "maxRowExclusive")
        ):
            raise ValueError("Planned regional tile has no sample window")
        grid = {
            "width": window.get("maxColumnExclusive", 0) - window.get("minColumn", 0),
            "height": window.get("maxRowExclusive", 0) - window.get("minRow", 0),
            "blocksPerPixel": spacing,
            "anchorX": bounds["minX"],
            "anchorZ": bounds["minZ"],
            "sampleRule": "clamped-cell-centre-v1",
            "rowOrder": "z-south-x-east",
        }
        tile_grid(
            {
                "blockBounds": tile.get("bounds"),
                "grid": grid,
                "globalGrid": global_grid,
                "sampleWindow": window,
            }
        )
        for row in range(window["minRow"], window["maxRowExclusive"]):
            start = row * width + window["minColumn"]
            stop = row * width + window["maxColumnExclusive"]
            if any(occupied[start:stop]):
                raise ValueError("Regional plan assigns one sample to multiple owners")
            occupied[start:stop] = b"\1" * (stop - start)
    # Plans describe full retained-grid coverage; gaps come from pending work.
    if not all(occupied):
        raise ValueError("Regional plan leaves retained samples without an owner")
    tiles, seen, attempts = [], set(), set()
    source_versions = {}
    resource_identity = None
    for reference in references:
        if not isinstance(reference, dict):
            raise ValueError("Invalid regional receipt reference")
        identifier = reference.get("id")
        if identifier not in by_id or identifier in seen:
            raise ValueError("Unknown or duplicate completed regional tile")
        seen.add(identifier)
        planned_tile = by_id[identifier]
        request_path = verify_reference(root, reference.get("request"))
        worker_path = verify_reference(root, reference.get("workerResult"))
        attempt_root = request_path.parent
        if (
            request_path.name != "request.json"
            or worker_path != attempt_root / "worker-result.json"
            or attempt_root in attempts
        ):
            raise ValueError(
                "Regional receipt points to a different or aliased attempt"
            )
        attempts.add(attempt_root)
        request = read_json(request_path)
        for key, expected in (
            ("globalGrid", global_grid),
            ("sampleWindow", planned_tile["sampleWindow"]),
            ("blockBounds", planned_tile["bounds"]),
            ("blocksPerPixel", spacing),
            ("scenarioSha256", plan["scenario"]["sha256"]),
            ("layers", plan.get("layers")),
            ("codeIdentity", plan.get("codeIdentity")),
            ("sourceProvenance", False),
        ):
            if request.get(key) != expected:
                raise ValueError(f"Regional tile request differs from frozen {key}")
        result, tile = verify_worker_result(attempt_root, request)
        inventory = read_json(
            verify_reference(attempt_root, result["inputs"]["inventory"])
        )
        identity = {
            key: inventory.get(key)
            for key in (
                "javaVersion",
                "javaVendor",
                "minecraftVersion",
                "packOrder",
                "surfaceBiomes",
            )
        }
        identity["resolvedPresetSha256"] = result["inputs"]["preset"]["sha256"]
        identity["resources"] = sorted(
            (value.get("resource", value["path"]), value["sha256"])
            for value in inventory["resources"]
        )
        if resource_identity is not None and resource_identity != identity:
            raise ValueError(
                "Regional tiles contain incompatible runtime or resource identities"
            )
        resource_identity = identity
        if tile.quality:
            for record in tile.quality["generationInventory"]["inventory"]["records"]:
                key = tuple(
                    record.get(name)
                    for name in ("dataset", "provider", "zoom", "resource")
                )
                versions = source_versions.setdefault(key, set())
                versions.update(
                    (version["sha256"], version["bytes"])
                    for version in record["versions"]
                )
                if len(versions) > 1:
                    raise ValueError(
                        "Regional tiles contain mixed consumed source byte versions"
                    )
        tiles.append(tile)
    if index["status"] != ("complete" if len(tiles) == len(planned) else "partial"):
        raise ValueError("Regional status differs from verified tile coverage")
    if tiles and any(tile.settings != tiles[0].settings for tile in tiles):
        raise ValueError("Regional tiles contain different effective profiles")
    outcomes = index.get("tileOutcomes")
    if (
        not isinstance(outcomes, dict)
        or set(outcomes) != set(by_id)
        or any(
            value not in ("pending", "complete", "failed", "interrupted")
            for value in outcomes.values()
        )
        or {identifier for identifier, value in outcomes.items() if value == "complete"}
        != seen
    ):
        raise ValueError("Regional tile outcomes differ from verified receipts")
    coverage = index.get("coverage")
    if not isinstance(coverage, dict):
        raise ValueError("Regional preview has no machine-readable coverage")
    valid = sum(tile.receipt["statistics"]["validSamples"] for tile in tiles)
    completed = sum(tile.receipt["statistics"]["plannedSamples"] for tile in tiles)
    for key, expected in (
        ("plannedTiles", len(planned)),
        ("completeTiles", len(tiles)),
        ("failedTiles", sum(value == "failed" for value in outcomes.values())),
        (
            "interruptedTiles",
            sum(value == "interrupted" for value in outcomes.values()),
        ),
        ("plannedSamples", width * height),
        ("completedSamples", completed),
        ("validSamples", valid),
        ("missingSamples", width * height - valid),
    ):
        if type(coverage.get(key)) is not int or coverage[key] != expected:
            raise ValueError(f"Regional coverage has an incorrect {key} count")
    if coverage.get("complete") is not (len(tiles) == len(planned)):
        raise ValueError(
            "Regional coverage completion flag differs from verified receipts"
        )
    if digest(index_path) != frozen_index:
        raise ValueError("Regional preview changed while reading its receipts")
    return index, tiles
