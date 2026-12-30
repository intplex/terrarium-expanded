"""Summarize retained columns and comparable runtime identities."""

from __future__ import annotations

import gzip
import hashlib
import json
import math
from collections import Counter

from visualtest.runtime.bundle_identity import player_pack_identity
from visualtest.runtime.bundle_identity import runtime_identity as _runtime_identity

from .inputs import _area, _bounds, _hash


def _column_metrics(bundle, bounds):
    path = bundle / "data/columns.json.gz"
    if not path.is_file():
        return None, "No complete column measurements were retained."
    # Read one bounded scene at a time, never a whole-survey voxel/map array.
    with gzip.open(path, "rt", encoding="utf-8-sig") as stream:
        document = json.load(stream)
    columns = document.get("columns")
    width = bounds["maxXExclusive"] - bounds["minX"]
    if (
        _bounds(document.get("bounds")) != bounds
        or not isinstance(columns, list)
        or len(columns) != _area(bounds)
    ):
        return None, "Column coverage is partial or differs from planned scored bounds."
    known, wet, ice, dry, heights, biomes = 0, 0, 0, 0, [], Counter()
    for i, column in enumerate(columns):
        if (
            column.get("x") != bounds["minX"] + i % width
            or column.get("z") != bounds["minZ"] + i // width
        ):
            return (
                None,
                "Column coordinates do not form the declared north-up footprint.",
            )
        y = column.get("groundY")
        valid = (
            isinstance(y, (int, float))
            and not isinstance(y, bool)
            and math.isfinite(y)
            and not column.get("unknownGround", False)
        )
        known += valid
        if valid:
            heights.append(y)
        wet += column.get("waterTopY") is not None
        ice += column.get("iceY") is not None
        dry += column.get("surfaceWater") == "dry-ground" and valid
        biome = column.get("biomeId")
        if isinstance(biome, str):
            biomes[biome] += 1
    return {
        "measuredColumns": len(columns),
        "knownGroundColumns": known,
        "unknownGroundColumns": len(columns) - known,
        "selectedWaterColumns": wet,
        "iceColumns": ice,
        "dryGroundColumns": dry,
        "groundMinY": min(heights) if heights else None,
        "groundMaxY": max(heights) if heights else None,
        "biomeColumns": dict(sorted(biomes.items())),
        "snapshotTick": document.get("snapshotTick"),
    }, "Complete coordinate-validated scored column measurements."


def _canonical_hash(value):
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode()
    ).hexdigest()


def _cached_column_metrics(bundle, bounds, expected_hash, cache):
    path = bundle / "data/columns.json.gz"
    if not path.is_file():
        return None, "No complete column measurements were retained."
    stat = path.stat()
    signature = {
        "path": str(path),
        "size": stat.st_size,
        "mtimeNs": stat.st_mtime_ns,
        "ctimeNs": stat.st_ctime_ns,
        "expectedSha256": expected_hash,
        "bounds": bounds,
        "policy": 1,
    }
    key = str(path)
    previous = cache.get(key)
    if isinstance(previous, dict) and previous.get("signature") == signature:
        payload = previous.get("payload")
        if isinstance(payload, dict) and previous.get(
            "payloadDigest"
        ) == _canonical_hash(payload):
            return payload["metrics"], payload["explanation"]
    if expected_hash and _hash(path) != expected_hash:
        return None, "Column bytes differ from their retained artifact SHA-256."
    metrics, explanation = _column_metrics(bundle, bounds)
    payload = {"metrics": metrics, "explanation": explanation}
    cache[key] = {
        "signature": signature,
        "payload": payload,
        "payloadDigest": _canonical_hash(payload),
    }
    return metrics, explanation


def _identity(manifest):
    runtime = manifest.get("runtime", {}).get("contentFingerprints")
    world = manifest.get("world", {})
    profile = world.get("earth_profile")
    assets, seed = manifest.get("mappingRecoveryAssets"), manifest.get("requestedSeed")
    if not runtime or not isinstance(profile, dict) or not assets or seed is None:
        return None
    runtime = _runtime_identity(runtime)
    properties = manifest.get("serverProperties")
    # Staging changes each tile's spawn preset. Retain source pack bytes and
    # priority here; the effective profile below excludes only that location.
    packs = player_pack_identity(manifest.get("configurationSource"), source_bytes=True)
    dimensions = {
        key: world.get(key) for key in ("dimension_min_y", "dimension_height")
    }
    if (
        runtime is None
        or not isinstance(properties, dict)
        or type(properties.get("generate-structures")) is not bool
        or packs is None
        or any(type(value) is not int for value in dimensions.values())
    ):
        return None
    profile = {
        k: v
        for k, v in profile.items()
        if k
        not in ("spawnLatitude", "spawnLongitude", "spawn_latitude", "spawn_longitude")
    }
    return {
        "seed": seed,
        "zoom": profile.get("zoom"),
        "runtimeDigest": _canonical_hash(runtime),
        "profileDigest": _canonical_hash(profile),
        "mappingResourcesDigest": _canonical_hash(assets),
        "serverPropertiesDigest": _canonical_hash(properties),
        "enabledPlayerPacksDigest": _canonical_hash(packs),
        "dimensionLimits": dimensions,
    }
