"""Frozen, plan-wide source replay selection and retained input validation."""

from __future__ import annotations

import math
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import urlsplit

from visualtest.previews.bundle import (
    BOUND_KEYS,
    SHA256,
    SPACINGS,
    block_bounds,
    entry,
    integer,
    read_json,
    verify_reference,
)

MAX_REPLAY_SAMPLES = 4096


def is_derived_registry_cache(record: Mapping[str, object]) -> bool:
    """Identify memoized rule lookups that may differ between regional workers.

    Regional readers retain and verify these records without rejecting lookup
    history differences. Controlled comparison and parity remain conservative.
    """
    return all(
        record.get(name) == value
        for name, value in (
            ("dataset", "recovery-registry-cache"),
            ("provider", "local-file:"),
            ("zoom", -1),
            ("resource", "registry-resolved-cache"),
        )
    )


def scenario_bounds(document: dict, scenario: Path, project: Path) -> dict:
    """Resolve only replay coordinates; Java still validates the complete preset."""
    region = document.get("region")
    if not isinstance(region, dict):
        raise ValueError("Source replay requires a scenario region or explicit bounds")
    if "blockBounds" in region:
        return block_bounds(region["blockBounds"])
    settings = document.get("settings", {})
    if not isinstance(settings, dict):
        raise ValueError("Source replay requires scenario settings")
    resource = "data/terrarium_expanded/worldgen/world_preset/earth.json"
    if "presetFile" in settings:
        preset_path = scenario.parent / settings["presetFile"]
    elif settings.get("base") == "bundled":
        preset_path = project / "common/src/main/resources" / resource
    elif settings.get("base") == "server-earth":
        preset_path = project / "datapacks/server-earth" / resource
    else:
        raise ValueError("Source replay requires a supported scenario preset")
    preset = read_json(preset_path)
    try:
        profile = preset["dimensions"]["minecraft:overworld"]["generator"][
            "biome_source"
        ]
        zoom = settings.get("presetOverrides", {}).get("zoom", profile.get("zoom", 8))
        zoom = integer(zoom, "replay Earth zoom", 8, 12)
        center = region["center"]
        latitude, longitude = center["latitude"], center["longitude"]
        if any(
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            for value in (latitude, longitude)
        ) or not (
            -85.0511287798066 <= latitude <= 85.0511287798066
            and -180 <= longitude <= 180
        ):
            raise ValueError("Replay region centre is outside Mercator coordinates")
        from visualtest.surveys.plan import _project

        x, z = _project(longitude, latitude, zoom)
        half_span = (256 << zoom) // 2
        x = max(-half_span, min(half_span - 1, math.floor(x)))
        z = max(-half_span, min(half_span - 1, math.floor(z)))
        width = integer(region["chunks"]["width"], "region chunk width", 1, 32)
        depth = integer(region["chunks"]["depth"], "region chunk depth", 1, 32)
    except (KeyError, TypeError, AttributeError) as error:
        raise ValueError(
            "Cannot resolve source replay coordinates from scenario"
        ) from error
    min_x, min_z = (x // 16 - width // 2) * 16, (z // 16 - depth // 2) * 16
    return block_bounds(
        dict(zip(BOUND_KEYS, (min_x, min_z, min_x + width * 16, min_z + depth * 16)))
    )


def replay_sampling(bounds: dict, spacing: int) -> dict:
    """Select once on the parent grid, so dividing execution cannot reset the cap."""
    bounds = block_bounds(bounds)
    if type(spacing) is not int or spacing not in SPACINGS:
        raise ValueError("Replay requires supported retained sample spacing")
    width = (bounds["maxXExclusive"] - bounds["minX"] + spacing - 1) // spacing
    height = (bounds["maxZExclusive"] - bounds["minZ"] + spacing - 1) // spacing
    stride_u, stride_v = (width + 63) // 64, (height + 63) // 64
    points = [
        {
            "sampleIndex": v * width + u,
            "u": u,
            "v": v,
            "x": min(
                bounds["maxXExclusive"] - 1, bounds["minX"] + u * spacing + spacing // 2
            ),
            "z": min(
                bounds["maxZExclusive"] - 1, bounds["minZ"] + v * spacing + spacing // 2
            ),
        }
        for v in range(0, height, stride_v)
        for u in range(0, width, stride_u)
    ]
    return {
        "policy": "retained-grid-stride-v1",
        "maxSamples": MAX_REPLAY_SAMPLES,
        "width": width,
        "height": height,
        "strideU": stride_u,
        "strideV": stride_v,
        "points": points,
    }


def _clock(value, label: str) -> None:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value < 0
    ):
        raise ValueError(f"Invalid source evidence clock: {label}")


def _inventory(root: Path, reference: dict, phase: str, identifier: str) -> dict:
    wrapper = read_json(verify_reference(root, reference), max_bytes=16 * 1024 * 1024)
    entry(wrapper, "preview-source-inventory")
    if wrapper.get("phase") != phase or wrapper["id"] != identifier + "-" + phase:
        raise ValueError("Source inventory belongs to another phase or preview")
    _clock(wrapper.get("wallTimeSeconds"), phase)
    inventory = wrapper.get("inventory")
    verify_consumed_inventory(inventory, phase)
    return wrapper


def verify_consumed_inventory(inventory: object, phase: str) -> dict:
    """Validate the shared raw decoder inventory used by preview and Minecraft tools."""
    if not isinstance(inventory, dict):
        raise ValueError("Missing consumed source inventory")
    entry(inventory, "source-input-inventory")
    if (
        inventory.get("phase") != phase
        or inventory.get("scope") != "conservative-batch"
        or inventory.get("identityPolicy") != "sha256-of-exact-decoder-input-bytes-v1"
        or inventory.get("reconstructsBytes") is not False
        or inventory.get("perTileEqualitySupported") is not False
    ):
        raise ValueError("Unsupported consumed-input identity scope or policy")
    records = inventory.get("records")
    if not isinstance(records, list) or len(records) > 65536:
        raise ValueError("Invalid source inventory record count")
    keys, identifiers = set(), set()
    changed = missing = 0
    stable = bool(records)
    for record in records:
        if not isinstance(record, dict) or any(
            not isinstance(record.get(name), str) or not record[name]
            for name in ("id", "dataset", "provider", "resource")
        ):
            raise ValueError(
                "Source inventory requires dataset, provider and resource identities"
            )
        zoom = record.get("zoom")
        if zoom is not None:
            integer(zoom, "source tile zoom", -1, 30)
        provider = urlsplit(record["provider"])
        if (
            provider.username
            or provider.password
            or provider.query
            or provider.fragment
        ):
            raise ValueError("Source provider identity must be credential-free")
        key = (record["dataset"], record["provider"], zoom, record["resource"])
        if key in keys or record["id"] in identifiers:
            raise ValueError("Duplicate consumed input key or record ID")
        keys.add(key)
        identifiers.add(record["id"])
        integer(record.get("observations"), "source observations", 1, (1 << 63) - 1)
        versions = record.get("versions")
        if not isinstance(versions, list):
            raise ValueError("Missing consumed source byte versions")
        hashes = set()
        for version in versions:
            if not isinstance(version, dict) or not SHA256.fullmatch(
                str(version.get("sha256", ""))
            ):
                raise ValueError("Invalid consumed source SHA-256")
            integer(version.get("bytes"), "consumed input bytes", 0, (1 << 63) - 1)
            if version["sha256"] in hashes:
                raise ValueError("Duplicate consumed source version")
            hashes.add(version["sha256"])
        if record.get("changedBytes") is not (len(hashes) > 1):
            raise ValueError("Incorrect source changed-bytes flag")
        outcomes, origins = record.get("outcomes"), record.get("origins")
        if (
            not isinstance(outcomes, list)
            or not outcomes
            or any(
                not isinstance(value, str)
                or value
                not in {
                    "decoded",
                    "missing",
                    "unavailable",
                    "identity-unavailable",
                    "decode-failed",
                }
                for value in outcomes
            )
            or len(set(outcomes)) != len(outcomes)
            or not isinstance(origins, list)
            or not origins
            or any(
                not isinstance(value, str)
                or value
                not in {
                    "network",
                    "disk",
                    "memory",
                    "resource",
                    "resource-memory",
                    "request",
                    "unknown",
                    "known-missing-memory",
                }
                for value in origins
            )
            or len(set(origins)) != len(origins)
        ):
            raise ValueError("Unsupported consumed-input outcome or origin")
        if "decoded" in outcomes and not versions:
            raise ValueError("Decoded source requires its byte identity")
        changed += len(hashes) > 1
        missing += any(value in {"missing", "unavailable"} for value in outcomes)
        stable = (
            stable
            and len(hashes) == 1
            and outcomes == ["decoded"]
            and record["provider"] != "unavailable"
        )
    for key, expected in (
        ("recordCount", len(records)),
        ("changedKeys", changed),
        ("missingKeys", missing),
    ):
        if type(inventory.get(key)) is not int or inventory[key] != expected:
            raise ValueError(f"Incorrect consumed-input count: {key}")
    if inventory.get("stableBatchIdentity") is not stable:
        raise ValueError("Unsupported claim of stable source identity")
    return inventory


def verify_quality(root: Path, tile, request: dict) -> dict | None:
    """Verify every quality dependency before exposing it to offline renderers."""
    reference = tile.receipt.get("sourceQuality")
    if reference is None:
        if "sourceProvenance" in request or "quality" in request.get("layers", []):
            raise ValueError("Worker did not retain source quality evidence")
        return None
    quality = read_json(verify_reference(root, reference))
    entry(quality, "preview-source-quality")
    if (
        quality["id"] != request["id"]
        or quality.get("coveragePolicy") != "snapshot-input-support-v1"
        or quality.get("coverageFrom") != "retained-base-planes"
        or quality.get("scope") != "conservative-batch"
        or quality.get("generationStatus") != "complete"
    ):
        raise ValueError("Unsupported source quality policy or incomplete generation")
    inventory_refs = quality.get("inventory")
    if not isinstance(inventory_refs, dict) or "generation" not in inventory_refs:
        raise ValueError("Missing generation input inventory")
    quality["generationInventory"] = _inventory(
        root, inventory_refs["generation"], "preview-generation", request["id"]
    )
    timing = quality.get("timing", {})
    _clock(timing.get("generationSeconds"), "generation")
    _clock(timing.get("replaySeconds"), "replay")
    replay = request.get("sourceProvenance", False)
    if type(replay) is not bool:
        raise ValueError("sourceProvenance must be a boolean")
    if replay != ("provenance" in quality) or replay != ("replay" in inventory_refs):
        raise ValueError("Replay artifacts differ from the frozen request")
    if replay:
        quality["replayInventory"] = _inventory(
            root, inventory_refs["replay"], "preview-replay", request["id"]
        )
        quality["provenanceReference"] = quality["provenance"]
        provenance = read_json(
            verify_reference(root, quality["provenance"]), max_bytes=32 * 1024 * 1024
        )
        _verify_provenance(provenance, tile, request)
        quality["provenance"] = provenance
    return quality


def _verify_provenance(provenance: dict, tile, request: dict) -> None:
    entry(provenance, "preview-source-provenance")
    expected = replay_sampling(
        tile.receipt["blockBounds"], tile.receipt["grid"]["blocksPerPixel"]
    )
    if (
        request.get("provenanceSampling") != expected
        or provenance.get("sampling") != expected
        or provenance["id"] != request["id"]
        or provenance.get("phase") != "preview-replay"
        or provenance.get("algorithmStage") != "pre-snapshot-refinement"
        or provenance.get("status") not in {"complete", "partial", "failed"}
    ):
        raise ValueError("Source replay differs from its frozen plan, phase or grid")
    _clock(provenance.get("wallTimeSeconds"), "provenance")
    observations = provenance.get("observations")
    if not isinstance(observations, list) or len(observations) != len(
        expected["points"]
    ):
        raise ValueError("Replay must retain an outcome for every planned point")
    completed = 0
    for observation, point in zip(observations, expected["points"], strict=True):
        if not isinstance(observation, dict) or any(
            observation.get(key) != value or type(observation.get(key)) is not int
            for key, value in point.items()
        ):
            raise ValueError("Replay observation has incorrect parent coordinates")
        if observation.get("status") == "complete":
            record = observation.get("provenance")
            if (
                not isinstance(record, dict)
                or record.get("phase") != "preview-replay"
                or any(record.get(key) != point[key] for key in ("x", "z"))
                or type(record.get("inBounds")) is not bool
            ):
                raise ValueError("Invalid production replay observation")
            _verify_trace(record)
            completed += 1
        elif (
            observation.get("status") != "failed"
            or not isinstance(observation.get("error"), str)
            or "provenance" in observation
        ):
            raise ValueError(
                "Failed replay must retain its error without a successful decision"
            )
    status = (
        "complete"
        if completed == len(observations)
        else "partial"
        if completed
        else "failed"
    )
    if provenance["status"] != status:
        raise ValueError("Replay status differs from observed outcomes")
    for key, expected_count in (
        ("plannedSamples", len(observations)),
        ("completeSamples", completed),
        ("failedSamples", len(observations) - completed),
    ):
        if type(provenance.get(key)) is not int or provenance[key] != expected_count:
            raise ValueError(f"Incorrect replay observation count: {key}")


def _nullable_number(value, name: str) -> None:
    if value is not None and (
        isinstance(value, bool)
        or not isinstance(value, (float, int))
        or not math.isfinite(value)
    ):
        raise ValueError(f"Invalid replay numeric field: {name}")


def _verify_trace(trace: dict) -> None:
    integer(trace.get("targetZoom"), "replay target zoom", 8, 12)
    for name in ("rawMeters", "effectiveMeters"):
        _nullable_number(trace.get(name), name)
    for name in ("terrainY", "projectedPixelX", "projectedPixelY"):
        if trace.get(name) is not None:
            integer(trace[name], name, -(1 << 31), (1 << 31) - 1)
    for name in (
        "oceanClassified",
        "rawSurfaceWater",
        "surfaceWaterDataAvailable",
        "sampledSurfaceWater",
        "sampledSurfaceWaterDataAvailable",
        "sampledSurfaceWaterPixelKnown",
        "seamPixelPatched",
    ):
        if trace.get(name) is not None and type(trace[name]) is not bool:
            raise ValueError(f"Invalid nullable replay boolean: {name}")
    for name in ("configuredOverride", "automaticRecovery"):
        decision = trace.get(name)
        if (
            not isinstance(decision, dict)
            or not isinstance(decision.get("reason"), str)
            or not decision["reason"]
        ):
            raise ValueError(f"Invalid replay recovery decision: {name}")
        if decision.get("sourceZoom") is not None:
            integer(decision["sourceZoom"], "recovery source zoom", 0, 30)
        _nullable_number(decision.get("resultMeters"), "recovery result metres")
    fallback = trace.get("fallbackPixels", [])
    if not isinstance(fallback, list) or len(fallback) > 4096:
        raise ValueError("Invalid replay fallback pixel list")
    pixels = fallback + (
        [trace["primarySource"]] if trace.get("primarySource") is not None else []
    )
    for pixel in pixels:
        if (
            not isinstance(pixel, dict)
            or not isinstance(pixel.get("stage"), str)
            or not pixel["stage"]
        ):
            raise ValueError("Invalid replay source pixel")
        integer(pixel.get("zoom"), "source pixel zoom", 0, 30)
        for name in ("tileX", "tileZ", "pixelX", "pixelY"):
            integer(pixel.get(name), name, 0, (1 << 31) - 1)
        _nullable_number(pixel.get("meters"), "source pixel metres")
        if pixel.get("meters") is None or (
            pixel.get("pngSha256") is not None
            and not SHA256.fullmatch(str(pixel["pngSha256"]))
        ):
            raise ValueError("Invalid replay source pixel metres or identity")
