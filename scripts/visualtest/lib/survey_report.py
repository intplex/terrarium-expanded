"""Atlas of independent retained scenes; absent evidence never becomes ocean."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import gzip
import hashlib
import html
import json
import math
import os
from pathlib import Path
import re
import struct
from typing import Any, Literal, overload
from urllib.parse import quote
import uuid

from bundle_identity import player_pack_identity, runtime_identity as _runtime_identity
from backends import backend_identity, verify_backend_identity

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
    path: Path, *, optional: Literal[False] = False,
) -> tuple[dict[str, Any], str]: ...


@overload
def _json_with_sha(
    path: Path, *, optional: Literal[True],
) -> tuple[dict[str, Any] | None, str | None]: ...


def _json_with_sha(
    path: Path, *, optional: bool = False,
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


def _initial_tile(tile, record):
    components = [
        {
            "id": "survey:" + name,
            "label": "Survey " + name.replace("-", " "),
            **component,
        }
        for name, component in record.get("components", {}).items()
        if isinstance(component, dict)
    ]
    explanation = "This planned tile has no retained run yet."
    if record.get("state") in ("failed", "interrupted"):
        reasons = [
            str(component["explanation"])
            for component in components
            if component.get("explanation")
            and component.get("status") in ("failed", "incomplete", "unavailable")
        ]
        explanation = (
            record.get("explanation")
            or "; ".join(reasons)
            or "The tile stopped before retaining a readable run."
        )
    return {
        "id": tile["id"],
        "bounds": tile["bounds"],
        "gridX": tile["gridX"],
        "gridZ": tile["gridZ"],
        "state": record.get("state", "pending"),
        "status": "failed"
        if record.get("state") in ("failed", "interrupted")
        else "incomplete"
        if record.get("state") == "in_progress"
        else "missing",
        "runId": record.get("runId"),
        "pipelineStatus": "not_recorded",
        "launcherStatus": "not_recorded",
        "explanation": explanation,
        "metrics": None,
        "layers": {},
        "originalLayers": {},
        "components": components,
        "captures": [],
        "identity": None,
    }


def _not_ready(output, reason):
    """An active producer may not have published its initial evidence yet."""
    output.update(
        status="incomplete", explanation="The tile is still running: " + reason
    )
    output["components"].append(
        {
            "id": "artifact-readiness",
            "label": "Initial evidence readiness",
            "status": "incomplete",
            "explanation": reason,
        }
    )
    return output


def _inspect_map_tile(directory, plan, tile, record, cache):
    """Map coverage is actual rendered surface, never extracted block metrics."""
    output = _initial_tile(tile, record)
    output["renderedColumns"] = 0
    spelling = record.get("exportDirectory") or record.get("runDirectory")
    if not spelling:
        return output
    bundle = Path(spelling)
    bundle = (
        (directory / bundle).resolve() if not bundle.is_absolute() else bundle.resolve()
    )
    if not bundle.is_dir():
        output["explanation"] = (
            "The recorded map bundle is unavailable; no surface pixels are invented."
        )
        return output
    launcher = _json(bundle / "launch-status.json", optional=True) or {}
    if record.get("state") == "in_progress" and launcher.get("status") not in (
        "success",
        "failed",
    ):
        return _not_ready(
            output, "Waiting for a closed producer and verified map export."
        )
    from survey_run import _inspect_run

    _, passed = _inspect_run(directory, {**record, "evidenceMode": "maps"}, tile)
    manifest, results = _json(bundle / "manifest.json"), _json(bundle / "results.json")
    if manifest.get("region", {}).get("zoom") != plan["zoom"]:
        raise ValueError("Retained Earth zoom differs from the survey plan")
    output.update(
        runId=manifest["runId"],
        pipelineStatus=results["status"],
        launcherStatus=launcher["status"],
        identity=_identity(manifest),
        bundlePath=_relative_url(directory, bundle),
        status="passed"
        if passed and record.get("state") == "complete"
        else "failed"
        if not passed or record.get("state") == "failed"
        else "incomplete",
        explanation="Actual Squaremap surface rendered from FULL Earth chunks; detailed measurements and screenshots were not requested. A successful map does not certify terrain correctness.",
    )
    output["components"] = list(results.get("componentOutcomes", []))
    for name, component in record.get("components", {}).items():
        output["components"].append(
            {
                "id": "survey:" + name,
                "label": name.replace("-", " ").capitalize(),
                **component,
            }
        )
    for key, filename in (
        ("report", "report.html"),
        ("manifest", "manifest.json"),
        ("results", "results.json"),
    ):
        if (bundle / filename).is_file():
            output[key] = _relative_url(directory, bundle / filename)
    if not passed:
        output["explanation"] = (
            "The map producer failed; partial surface pixels are not counted as completed coverage. Inspect the retained run and component outcomes."
        )
        return output
    from survey_png import _decode, thumbnail_png

    surface = bundle / "images/surface.png"
    raw = surface.read_bytes()
    width, height, rgba = _decode(raw)
    bounds = tile["bounds"]
    if (width, height) != (
        bounds["maxXExclusive"] - bounds["minX"],
        bounds["maxZExclusive"] - bounds["minZ"],
    ):
        raise ValueError("Map dimensions differ from planned scored bounds")
    if any(alpha != 255 for alpha in rgba[3::4]):
        raise ValueError("Squaremap source contains unobserved transparent columns")
    source_hash = hashlib.sha256(raw).hexdigest()
    preview = directory / "thumbnails" / (source_hash + "-64.png")
    cached_preview = cache.get("preview:" + source_hash)
    if not (
        preview.is_file()
        and isinstance(cached_preview, dict)
        and cached_preview.get("sha256") == _hash(preview)
    ):
        cache["preview:" + source_hash] = thumbnail_png(surface, preview, max_edge=64)
    output["layers"]["surface"] = _relative_url(directory, preview)
    output["originalLayers"]["surface"] = _relative_url(directory, surface)
    # Rendered evidence remains observed when later retention/cleanup bookkeeping
    # fails. Keep the tile/component failure separate from actual map coverage.
    output["renderedColumns"] = _area(bounds)
    output["_surfaceFile"] = str(surface)
    output["components"].append(
        {
            "id": "rendered-coverage",
            "label": "Squaremap coverage",
            "status": "complete",
            "explanation": f"{width * height:,} opaque source pixels match the exact scored bounds and renderer hash; no detailed block-column extraction was requested.",
        }
    )
    return output


def _inspect_tile(directory, plan, tile, record, cache):
    if record:
        verify_backend_identity(plan, record)
    if plan.get("evidenceMode", "diagnostics") == "maps":
        return _inspect_map_tile(directory, plan, tile, record, cache)
    output = _initial_tile(tile, record)
    spelling = record.get("exportDirectory") or record.get("runDirectory")
    if not spelling:
        return output
    bundle = Path(spelling)
    if not bundle.is_absolute():
        bundle = directory / bundle
    bundle = bundle.resolve()
    if not bundle.is_dir():
        output["explanation"] = (
            "The recorded bundle is unavailable; its map and columns are not invented."
        )
        return output
    try:
        launcher = _json(bundle / "launch-status.json", optional=True) or {}
    except json.JSONDecodeError:
        if record.get("state") != "in_progress":
            raise
        return _not_ready(output, "The launcher outcome is still being published.")
    active = record.get("state") == "in_progress" and launcher.get("status") not in (
        "success",
        "failed",
    )
    try:
        manifest = _json(bundle / "manifest.json", optional=active)
        results = _json(bundle / "results.json", optional=True) or {}
    except json.JSONDecodeError:
        if active:
            return _not_ready(
                output,
                "Initial metadata has not finished publication; no terminal launcher outcome is recorded.",
            )
        raise
    if manifest is None:
        return _not_ready(
            output,
            "The manifest has not been published yet; no terminal launcher outcome is recorded.",
        )
    if not active:
        verify_backend_identity(
            plan,
            manifest,
            results,
            launcher,
            _json(bundle / "launch.json", optional=True) or {},
        )
    run_id = manifest.get("runId")
    if run_id is not None and record.get("runId") and record["runId"] != run_id:
        raise ValueError("Progress and bundle run identities differ")
    if not isinstance(run_id, str):
        if active:
            return _not_ready(
                output, "The manifest has not published its run identity yet."
            )
        raise ValueError("The tile manifest has no valid run identity")
    if results and results.get("runId") is not None and results["runId"] != run_id:
        raise ValueError("Result identity differs from its tile manifest")
    if results and results.get("runId") is None and not active:
        raise ValueError("The final tile results have no run identity")
    if launcher and launcher.get("run_id") is not None and launcher["run_id"] != run_id:
        raise ValueError("Launcher identity differs from its tile manifest")
    if launcher and launcher.get("run_id") is None and not active:
        raise ValueError("The final launcher outcome has no run identity")
    scenario_hash = manifest.get("scenarioSha256")
    if scenario_hash is not None and scenario_hash != tile.get("scenarioSha256"):
        raise ValueError("Retained scenario identity differs from the planned tile")
    region = manifest.get("region") or {}
    if not isinstance(region, dict):
        raise ValueError("The tile region record is not an object")
    interior = region.get("interior")
    bounds_ready = isinstance(interior, dict) and all(
        key in interior for key in BOUND_KEYS
    )
    if bounds_ready and _bounds(interior) != _bounds(tile["bounds"]):
        raise ValueError("Retained scored bounds do not match the planned tile")
    if region.get("zoom") is not None and region["zoom"] != plan["zoom"]:
        raise ValueError("Retained Earth zoom differs from the survey plan")
    if active and (
        not bounds_ready or region.get("zoom") is None or scenario_hash is None
    ):
        return _not_ready(
            output,
            "The manifest has not published scored bounds, zoom and scenario identity yet.",
        )
    if _bounds(manifest.get("region", {}).get("interior")) != _bounds(tile["bounds"]):
        raise ValueError("Retained scored bounds do not match the planned tile")
    if manifest.get("region", {}).get("zoom") != plan["zoom"]:
        raise ValueError("Retained Earth zoom differs from the survey plan")
    if scenario_hash != tile.get("scenarioSha256"):
        raise ValueError("Retained scenario identity differs from the planned tile")
    output.update(
        runId=run_id,
        bundlePath=_relative_url(directory, bundle),
        pipelineStatus=results.get("status", manifest.get("status", "not_recorded")),
        launcherStatus=launcher.get("status", "not_recorded"),
        identity=_identity(manifest),
    )
    output["status"] = (
        "passed"
        if output["pipelineStatus"] == "passed"
        and output["launcherStatus"] == "success"
        else "failed"
        if "failed" in (output["pipelineStatus"], output["launcherStatus"])
        else "incomplete"
    )
    output["explanation"] = (
        f"World pipeline: {output['pipelineStatus']}; owning process: {output['launcherStatus']}. Terrain correctness is limited to explicitly declared checks."
    )
    for key, filename in (
        ("report", "report.html"),
        ("manifest", "manifest.json"),
        ("results", "results.json"),
        ("columns", "data/columns.json.gz"),
    ):
        path = _bundle_file(bundle, filename)
        if path:
            output[key] = _relative_url(directory, path)
    output["components"] = results.get("componentOutcomes") or [
        {
            "id": str(stage.get("id", "stage")),
            "label": str(stage.get("id", "stage")).replace("-", " "),
            "status": stage.get("status", "unknown"),
            "explanation": stage.get("reason")
            or stage.get("completionEvidence")
            or "No further stage explanation recorded.",
        }
        for stage in results.get("stages", [])
        if isinstance(stage, dict)
    ]
    for name, stage in record.get("components", {}).items():
        if isinstance(stage, dict):
            output["components"].append(
                {
                    "id": "survey:" + name,
                    "label": "Survey " + name,
                    "status": stage.get("status", "unknown"),
                    "explanation": stage.get(
                        "explanation", "No further survey-stage explanation recorded."
                    ),
                }
            )
    inventory = {
        a.get("path"): a for a in manifest.get("artifacts", []) if isinstance(a, dict)
    }
    dimensions = (
        tile["bounds"]["maxXExclusive"] - tile["bounds"]["minX"],
        tile["bounds"]["maxZExclusive"] - tile["bounds"]["minZ"],
    )
    for key, (_, relative) in LAYERS.items():
        image = _bundle_file(bundle, relative)
        if image:
            try:
                if _png_dimensions(image) != dimensions:
                    raise ValueError("Map dimensions differ from scored bounds")
                expected_hash = inventory.get(relative, {}).get("sha256")
                source_hash = _hash(image)
                if expected_hash and source_hash != expected_hash:
                    raise ValueError("Map hash differs from its retained inventory")
                output["originalLayers"][key] = _relative_url(directory, image)
                from survey_png import thumbnail_png

                preview = directory / "thumbnails" / (source_hash + "-64.png")
                preview.parent.mkdir(exist_ok=True)
                preview_key = "preview:" + source_hash
                previous = cache.get(preview_key)
                if not (
                    preview.is_file()
                    and isinstance(previous, dict)
                    and previous.get("sourceSha256") == source_hash
                    and previous.get("sha256") == _hash(preview)
                ):
                    cache[preview_key] = thumbnail_png(image, preview, max_edge=64)
                output["layers"][key] = _relative_url(directory, preview)
            except (OSError, ValueError) as error:
                output["components"].append(
                    {
                        "id": "map:" + key,
                        "label": "Map " + key,
                        "status": "unavailable",
                        "explanation": str(error),
                    }
                )
    try:
        output["metrics"], coverage_explanation = _cached_column_metrics(
            bundle,
            tile["bounds"],
            inventory.get("data/columns.json.gz", {}).get("sha256"),
            cache,
        )
    except (OSError, ValueError, TypeError, KeyError, EOFError) as error:
        coverage_explanation = f"Column measurements could not be validated: {error}"
    output["components"].append(
        {
            "id": "scored-coverage",
            "label": "Scored measurement coverage",
            "status": "complete" if output["metrics"] else "unavailable",
            "explanation": coverage_explanation,
        }
    )
    finding_path = _bundle_file(bundle, record.get("findingPath"))
    if finding_path:
        finding = _json(finding_path)
        if finding.get("runId") != run_id:
            raise ValueError("Finding identity differs from its tile manifest")
        output["finding"] = (
            _relative_url(directory, finding_path.with_suffix(".html"))
            if finding_path.with_suffix(".html").is_file()
            else _relative_url(directory, finding_path)
        )
        output["findingStatus"] = finding.get("status", "unknown")
        output["geographicMetrics"] = finding.get("geography", {}).get("metrics")
    for capture in manifest.get("captures", []):
        if (
            not isinstance(capture, dict)
            or capture.get("usefulness", {}).get("status") != "usable"
            or capture.get("status") not in ("complete", "passed")
        ):
            continue
        image = _bundle_file(bundle, capture.get("path"))
        if image and capture.get("sha256"):
            output["captures"].append(
                {
                    "tileId": tile["id"],
                    "id": capture.get("id", "capture"),
                    "path": _relative_url(directory, image),
                    "sha256": capture["sha256"],
                    "pose": capture.get("pose"),
                    "usefulness": capture["usefulness"],
                    "pipelineStatus": output["pipelineStatus"],
                    "_file": str(image),
                }
            )
    issues = []
    if not output["metrics"]:
        issues.append("complete scored column measurements are unavailable")
    missing_maps = sorted(set(LAYERS) - set(output["layers"]))
    if missing_maps:
        issues.append("required map layers are unavailable: " + ", ".join(missing_maps))
    if not inventory.get("data/columns.json.gz", {}).get("sha256"):
        issues.append("column measurements have no retained artifact hash")
    generated = manifest.get("region", {}).get("completion", {}).get("complete") is True
    closed = (
        manifest.get("liveSaveCompleted") is True
        and manifest.get("serverClosedNormally") is True
    )
    if not generated:
        issues.append("all declared FULL chunks are not certified")
    if not closed:
        issues.append("normal save and closure are not both certified")
    output["components"].append(
        {
            "id": "closure",
            "label": "Normal save and closure",
            "status": "passed" if closed else "incomplete",
            "explanation": "Normal saving and server closure were recorded."
            if closed
            else "The run has no complete normal-save/closure certification.",
        }
    )
    survey_failed = (
        record.get("state") in ("failed", "interrupted")
        or any(
            stage.get("status") == "failed"
            for stage in record.get("components", {}).values()
            if isinstance(stage, dict)
        )
        or output.get("findingStatus") == "failed"
    )
    if any(
        stage.get("status") in ("incomplete", "unavailable", "running")
        for stage in record.get("components", {}).values()
        if isinstance(stage, dict)
    ):
        issues.append("required survey components remain incomplete or unavailable")
    if survey_failed:
        output["status"] = "failed"
        issues.append(
            "required survey execution, analysis or export work failed; inspect component outcomes"
        )
    elif output["status"] != "failed" and (issues or record.get("state") != "complete"):
        output["status"] = "incomplete"
        if record.get("state") != "complete":
            issues.append("the runner has not recorded complete survey work")
    if issues:
        output["explanation"] += " Incomplete requirements: " + "; ".join(issues) + "."
    return output


def _gallery(tiles, limit):
    candidates = [tile for tile in tiles if tile["captures"]]
    chosen = []
    indices = sorted(
        {
            round(i * (len(candidates) - 1) / max(1, min(limit, len(candidates)) - 1))
            for i in range(min(limit, len(candidates)))
        }
    )
    for index in indices:
        for capture in candidates[index]["captures"]:
            if _hash(Path(capture["_file"])) == capture["sha256"]:
                chosen.append({k: v for k, v in capture.items() if k != "_file"})
                break
    return chosen


def _previous_attempts(directory, record):
    """Index earlier outcomes without counting their observations twice."""
    attempts = []
    for index, previous in enumerate(record.get("attempts", []), 1):
        if not isinstance(previous, dict):
            continue
        attempt = {
            "attemptNumber": previous.get("attemptNumber", index),
            "runId": previous.get("runId"),
            "state": previous.get("state", "unknown"),
            "pipelineStatus": previous.get("runStatus", "not_recorded"),
            "launcherStatus": previous.get("launcherStatus", "not_recorded"),
            "explanations": [
                str(stage.get("explanation", ""))
                for stage in previous.get("components", {}).values()
                if isinstance(stage, dict)
                and stage.get("status") in ("failed", "incomplete", "unavailable")
            ],
        }
        spelling = previous.get("exportDirectory") or previous.get("runDirectory")
        if spelling:
            bundle = Path(spelling)
            if not bundle.is_absolute():
                bundle = directory / bundle
            bundle = bundle.resolve()
            path = _bundle_file(bundle, "report.html")
            if path:
                attempt["report"] = _relative_url(directory, path)
        receipt = previous.get("interruptionReceipt")
        if isinstance(receipt, str):
            path = _bundle_file(directory, receipt)
            if path:
                attempt["interruptionReceipt"] = _relative_url(directory, path)
        attempts.append(attempt)
    return attempts


def _atomic_text(path, text):
    temporary = path.with_name("." + path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        with temporary.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _atlas(summary):
    def esc(value):
        return html.escape(str(value), quote=True)

    bounds = summary["blockBounds"]
    width, depth = (
        bounds["maxXExclusive"] - bounds["minX"],
        bounds["maxZExclusive"] - bounds["minZ"],
    )
    shapes = []
    for tile in summary["tiles"]:
        b = tile["bounds"]
        x, z = b["minX"] - bounds["minX"], b["minZ"] - bounds["minZ"]
        w, h = b["maxXExclusive"] - b["minX"], b["maxZExclusive"] - b["minZ"]
        status = tile["status"]
        stroke = (
            "#bfe6bc"
            if status == "passed"
            else "#ff7878"
            if status in ("failed", "invalid")
            else "#e3bd62"
        )
        image = tile["layers"].get("surface", "")
        sources = esc(json.dumps(tile["layers"], separators=(",", ":")))
        shapes.append(
            f'<a href="#tile-{esc(tile["id"])}"><title>{esc(tile["id"])} · {esc(tile["explanation"])} · X[{b["minX"]},{b["maxXExclusive"]}) Z[{b["minZ"]},{b["maxZExclusive"]})</title><rect x="{x}" y="{z}" width="{w}" height="{h}" fill="url(#missing)" stroke="{stroke}" stroke-width="2" vector-effect="non-scaling-stroke"/>'
        )
        if tile["layers"]:
            shapes.append(
                f'<image x="{x}" y="{z}" width="{w}" height="{h}" href="{esc(image)}" data-layers="{sources}" preserveAspectRatio="none" style="image-rendering:pixelated;{"display:none" if not image else ""}"/>'
            )
        shapes.append(
            f'<rect x="{x}" y="{z}" width="{w}" height="{h}" fill="none" stroke="{stroke}" stroke-width="2" vector-effect="non-scaling-stroke"/></a>'
        )
    stripe = max(8, width / 160)
    return f'<svg id="atlas" viewBox="0 0 {width} {depth}" data-width="{width}" data-depth="{depth}" role="img" aria-label="North-up survey atlas; hatching indicates missing or unplanned evidence"><defs><pattern id="missing" patternUnits="userSpaceOnUse" width="{stripe:.3f}" height="{stripe:.3f}"><rect width="100%" height="100%" fill="#333a3e"/><path d="M0 0L{stripe:.3f} {stripe:.3f}" stroke="#687076" stroke-width="1"/></pattern></defs><rect width="{width}" height="{depth}" fill="url(#missing)"/>{"".join(shapes)}</svg>'


def _render(summary):
    def esc(value):
        return html.escape(str(value), quote=True)

    coverage = summary["coverage"]
    maps = summary.get("evidenceMode") == "maps"
    coverage_count = (
        coverage["renderedColumns"] if maps else coverage["measuredColumns"]
    )
    coverage_fraction = coverage_count / coverage["requestedColumns"]
    coverage_label = "Rendered map" if maps else "Measured"
    count_label = "rendered map columns" if maps else "measured columns"
    options = "".join(
        f'<option value="{key}">{esc(label)}</option>'
        for key, (label, _) in LAYERS.items()
        if not maps or key == "surface"
    )
    atlas = (
        f'<p><label>Layer <select id="layer">{options}</select></label><button id="zoom-in">Zoom in</button><button id="zoom-out">Zoom out</button><button id="reset">Reset</button></p><p>Drag to pan. Click a tile to read its component outcomes. Missing layers remain hatched.</p>'
        + _atlas(summary)
    )
    if maps and not coverage_count:
        atlas = (
            '<section class="empty-map" role="status"><h2>No verified terrain map is available</h2>'
            "<p>No verified surface tiles are available. Inspect the tile outcomes and attempt logs below. "
            "The collapsed footprint marks the planned area with no observed terrain.</p></section>"
            '<details id="planned-footprint"><summary>Planned footprint — no rendered terrain</summary>'
            + atlas
            + "</details>"
        )
    overview = ""
    if maps:
        image = summary["overview"]
        resolution = (
            f"{image['width']} × {image['height']} pixels at {image['blocksPerPixel']} blocks per pixel. "
            "Native tile maps use one pixel per block column."
        )
        overview = (
            "<details><summary>Empty overview file</summary><p>"
            f'<a href="surface-overview.png">Download empty coverage PNG</a> · {resolution} '
            "Every pixel is transparent because no verified surface tiles are available.</p></details>"
            if not image["sourceTiles"]
            else f'<p><a href="surface-overview.png">Open regional overhead PNG ({image["width"]} × {image["height"]})</a> · {resolution} '
            "Transparent gaps are unobserved. Original native tile images remain linked below. "
            "No client screenshots or detailed column diagnostics were requested.</p>"
        )
    details = []
    for tile in summary["tiles"]:
        links = " · ".join(
            f'<a href="{esc(tile[key])}">{label}</a>'
            for key, label in (
                ("report", "Compact map report" if maps else "Original report"),
                ("finding", "Terrain finding"),
                ("columns", "Columns"),
                ("manifest", "Manifest"),
                ("results", "Results"),
                ("attemptLog", "Attempt log"),
            )
            if tile.get(key)
        )
        links += (
            " · "
            + " · ".join(
                f'<a href="{esc(path)}">Original {esc(name)} map</a>'
                for name, path in tile["originalLayers"].items()
            )
            if tile["originalLayers"]
            else ""
        )
        rows = "".join(
            f"<tr><td>{esc(row.get('label', row.get('id', 'component')))}</td><td>{esc(row.get('status', 'unknown'))}</td><td>{esc(row.get('explanation', ''))}</td></tr>"
            for row in tile["components"]
        )
        previous = ""
        if tile["previousAttempts"]:
            items = []
            for attempt in tile["previousAttempts"]:
                link = (
                    f'<a href="{esc(attempt["report"])}">Original attempt report</a>'
                    if attempt.get("report")
                    else "Original report unavailable"
                )
                if attempt.get("interruptionReceipt"):
                    link += f' · <a href="{esc(attempt["interruptionReceipt"])}">Interruption evidence</a>'
                items.append(
                    f"<li>Attempt {esc(attempt['attemptNumber'])} · {esc(attempt['runId'])} · survey {esc(attempt['state'])} · pipeline {esc(attempt['pipelineStatus'])} · launcher {esc(attempt['launcherStatus'])}. {esc('; '.join(attempt['explanations']))} {link}</li>"
                )
            previous = f"<details><summary>Previous attempts ({len(items)})</summary><ul>{''.join(items)}</ul></details>"
        details.append(
            f'<details id="tile-{esc(tile["id"])}"><summary>{esc(tile["id"])} — {esc(tile["status"])} · {tile.get("renderedColumns", 0) if maps else tile["metrics"]["measuredColumns"] if tile["metrics"] else 0:,} {count_label}</summary><p>{esc(tile["explanation"])}</p><p>{esc(tile["bounds"])}</p><p>{links}</p><table><tr><th>Component</th><th>Outcome</th><th>Explanation</th></tr>{rows}</table>{previous}</details>'
        )
    gallery = "".join(
        f'<figure><a href="{esc(capture["path"])}"><img loading="lazy" src="{esc(capture["path"])}" alt="Assessed useful Minecraft view from tile {esc(capture["tileId"])}"></a><figcaption>{esc(capture["tileId"])} · {esc(capture["id"])} · producer {esc(capture["pipelineStatus"])}</figcaption></figure>'
        for capture in summary["gallery"]
    )
    return (
        '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>Terrain survey: {esc(summary['surveyId'])}</title><style>body{{font:16px system-ui;max-width:1400px;margin:24px auto;padding:0 20px;background:#16201d;color:#edf1ed}}a{{color:#98d5f6}}table{{border-collapse:collapse;width:100%}}td,th{{padding:8px;border:1px solid #64716c;text-align:left;vertical-align:top}}svg{{display:block;width:100%;height:65vh;background:#333a3e}}img{{max-width:100%;height:auto}}details{{margin:12px 0;padding:8px;border:1px solid #64716c}}summary{{cursor:pointer}}.empty-map{{padding:12px 20px;border:2px solid #e3bd62;background:#302c20}}.gallery{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,420px),1fr));gap:16px}}figure{{margin:0}}code,pre{{white-space:pre-wrap;overflow-wrap:anywhere}}button,select{{font:inherit;margin:4px;padding:6px}}</style>"
        f"<h1>Terrain survey: {esc(summary['surveyId'])}</h1><p><strong>{coverage_label} coverage: {coverage_count:,} / {coverage['requestedColumns']:,} projected columns ({coverage_fraction:.2%}).</strong> {summary['tileCounts']['passed']:,} passed tiles; {summary['tileCounts']['failed']:,} failed; {summary['tileCounts']['incomplete']:,} incomplete; {summary['tileCounts']['missing']:,} missing; {summary['tileCounts']['invalid']:,} invalid.</p>"
        f"<p>Prior failed attempts: {summary['priorFailedAttempts']:,}. Earlier reports remain linked below; retries do not add duplicate coverage.</p>"
        f"<p>Planned footprint: {coverage['plannedScoredColumns']:,} projected columns ({coverage['plannedFraction']:.2%}) in {summary['plannedTileCount']:,} nonoverlapping scenes. Mode: {esc(summary['mode'])}; evidence: {esc(summary.get('evidenceMode', 'diagnostics'))}. Pipeline-passed {'rendered' if maps else 'measured'} coverage: {coverage.get('pipelinePassedRenderedColumns', 0) if maps else coverage['pipelinePassedColumns']:,} columns. These fractions measure projected columns, not square kilometres. Gaps remain unsurveyed; hatching never means ocean.</p>"
        "<p>Each tile is a separate fresh world at the recorded seed/settings. This is an atlas of observations, not a seamless saved world. Halos and duplicate outside-footprint observations are excluded from totals. A passing pipeline does not establish geographic correctness.</p>"
        f"<p>Runtime/profile comparability: <strong>{esc(summary['comparability']['status'])}</strong>. {esc(summary['comparability']['explanation'])}</p>"
        f"<p><strong>North ↑ · East →</strong> · Earth zoom {summary['zoom']} · X [{summary['blockBounds']['minX']}, {summary['blockBounds']['maxXExclusive']}) · Z [{summary['blockBounds']['minZ']}, {summary['blockBounds']['maxZExclusive']}). One native map pixel represents one block column.</p>"
        + atlas
        + (
            overview
            if maps
            else '<h2>Representative useful Minecraft views</h2><p>Only assessed usable images with verified hashes are selected; full original reports retain other evidence.</p><div class="gallery">'
            + (
                gallery
                or "<p>No verified usable client screenshots are available yet.</p>"
            )
            + "</div>"
        )
        + "<h2>Tile outcomes</h2>"
        + "".join(details)
        + '<p><a href="plan.json">Immutable survey plan</a> · <a href="survey-report.json">Lossless report summary</a>'
        + (
            ' · <a href="progress.json">Execution progress and attempts</a>'
            if summary["progressSha256"]
            else ""
        )
        + "</p><details><summary>Aggregate measurements and provenance</summary><pre>"
        + esc(
            json.dumps(
                {k: v for k, v in summary.items() if k not in ("tiles", "gallery")},
                indent=2,
            )
        )
        + "</pre></details>"
        + INTERACTION
        + "</html>"
    )


INTERACTION = """<script>
(() => {
    const atlas = document.getElementById('atlas');
    const width = +atlas.dataset.width, depth = +atlas.dataset.depth;
    let bounds = [0, 0, width, depth], drag = null, moved = false;
    function draw() { atlas.setAttribute('viewBox', bounds.join(' ')); }
    function zoom(factor) {
        if (bounds[2] * factor < 1 || bounds[2] * factor > width * 8) return;
        bounds = [bounds[0] + bounds[2] * (1 - factor) / 2,
                  bounds[1] + bounds[3] * (1 - factor) / 2,
                  bounds[2] * factor, bounds[3] * factor];
        draw();
    }
    document.getElementById('zoom-in').onclick = () => zoom(.5);
    document.getElementById('zoom-out').onclick = () => zoom(2);
    document.getElementById('reset').onclick = () => {
        bounds = [0, 0, width, depth]; draw();
    };
    document.getElementById('layer').onchange = event => {
        atlas.querySelectorAll('image[data-layers]').forEach(image => {
            const source = JSON.parse(image.dataset.layers)[event.target.value];
            if (source) {
                image.setAttribute('href', source); image.style.display = '';
            } else {
                image.removeAttribute('href'); image.style.display = 'none';
            }
        });
    };
    atlas.addEventListener('pointerdown', event => {
        const matrix = atlas.getScreenCTM();
        if (!matrix) return;
        drag = {x: event.clientX, y: event.clientY, inverse: matrix.inverse(),
                start: bounds.slice()};
        moved = false;
    });
    atlas.addEventListener('pointermove', event => {
        if (!drag) return;
        const dx = event.clientX - drag.x, dy = event.clientY - drag.y;
        moved ||= Math.abs(dx) + Math.abs(dy) > 4;
        bounds[0] = drag.start[0] - drag.inverse.a * dx - drag.inverse.c * dy;
        bounds[1] = drag.start[1] - drag.inverse.b * dx - drag.inverse.d * dy;
        draw();
    });
    window.addEventListener('pointerup', () => { drag = null; });
    document.querySelectorAll('a[href^="#tile-"]').forEach(link => {
        link.addEventListener('click', event => {
            if (moved) { event.preventDefault(); moved = false; return; }
            const section = document.querySelector(link.getAttribute('href'));
            if (section) section.open = true;
        });
    });
})();
</script>"""


def build_survey_report(directory: Path, *, max_captures: int = 6):
    """Rebuild derived reports without editing plans, progress or tile evidence."""
    if type(max_captures) is not int or not 0 <= max_captures <= 24:
        raise ValueError("Survey gallery limit must be 0..24")
    directory = Path(directory).resolve(strict=True)
    plan = _plan(directory)
    progress_record, progress_digest = _json_with_sha(
        directory / "progress.json", optional=True
    )
    progress = progress_record or {
        "planDigest": plan["planDigest"],
        "tiles": {},
    }
    if progress.get("planDigest") != plan["planDigest"] or not isinstance(
        progress.get("tiles"), dict
    ):
        raise ValueError("Survey progress belongs to a different plan")
    if set(progress["tiles"]) - {tile["id"] for tile in plan["tiles"]}:
        raise ValueError("Progress names an unplanned tile")
    try:
        cached = _json(directory / "survey-report-cache.json", optional=True) or {}
    except (OSError, ValueError):
        cached = {}
    cache = (
        cached.get("entries", {})
        if cached.get("planDigest") == plan["planDigest"]
        else {}
    )
    if not isinstance(cache, dict):
        cache = {}
    observed_runs, tiles = set(), []
    for tile in plan["tiles"]:
        record = progress["tiles"].get(tile["id"], {})
        if not isinstance(record, dict):
            raise ValueError("Each progress tile must be an object")
        try:
            result = _inspect_tile(directory, plan, tile, record, cache)
            if result["runId"] and result["runId"] in observed_runs:
                raise ValueError(
                    "A retained run was assigned to more than one survey tile"
                )
            if result["runId"]:
                observed_runs.add(result["runId"])
        except (OSError, ValueError, KeyError, TypeError) as error:
            result = _initial_tile(tile, record)
            result.update(
                status="invalid",
                explanation=f"Tile evidence could not be validated: {error}",
            )
        if isinstance(record.get("logPath"), str):
            log = _bundle_file(directory, record["logPath"])
            if log:
                result["attemptLog"] = _relative_url(directory, log)
        result["previousAttempts"] = _previous_attempts(directory, record)
        tiles.append(result)
    counts, aggregate, biomes, low, high = (
        Counter(t["status"] for t in tiles),
        Counter(),
        Counter(),
        [],
        [],
    )
    for tile in tiles:
        metric = tile["metrics"]
        if metric:
            for key in (
                "measuredColumns",
                "knownGroundColumns",
                "unknownGroundColumns",
                "selectedWaterColumns",
                "iceColumns",
                "dryGroundColumns",
            ):
                aggregate[key] += metric[key]
            biomes.update(metric["biomeColumns"])
            if metric["groundMinY"] is not None:
                low.append(metric["groundMinY"])
                high.append(metric["groundMaxY"])
    maps = plan.get("evidenceMode", "diagnostics") == "maps"
    observed = (
        [t for t in tiles if t.get("renderedColumns")]
        if maps
        else [t for t in tiles if t["metrics"]]
    )
    identities = [t["identity"] for t in observed if t["identity"] is not None]
    fingerprints = {json.dumps(identity, sort_keys=True) for identity in identities}
    comparable = (
        len(fingerprints) == 1 and len(identities) == len(observed) and bool(identities)
    )
    comparison = {
        "status": "matched"
        if comparable
        else "mixed"
        if len(fingerprints) > 1
        else "unverified",
        "explanation": "Recorded seed, content fingerprints, terrain profile and mapping resources match across observed tiles; per-tile spawn changes are excluded. This does not certify cross-world seam independence."
        if comparable
        else "Observed runtime/profile identities differ or are incomplete. Review individual tiles before interpreting boundaries as terrain defects.",
    }
    total, planned = (
        _area(plan["blockBounds"]),
        sum(_area(t["bounds"]) for t in plan["tiles"]),
    )
    summary = {
        "schemaVersion": 1,
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "surveyId": plan["surveyId"],
        "evidenceMode": plan.get("evidenceMode", "diagnostics"),
        "planDigest": plan["planDigest"],
        "planSha256": _hash(directory / "plan.json"),
        "progressSha256": progress_digest,
        "zoom": plan["zoom"],
        "mode": plan["mode"],
        "geographicBounds": plan.get("geographicBounds"),
        "blockBounds": plan["blockBounds"],
        "plannedTileCount": len(tiles),
        "plannedTiles": len(tiles),
        "completedTiles": counts["passed"],
        "failedTiles": counts["failed"] + counts["invalid"],
        "priorFailedAttempts": sum(
            attempt["state"] in ("failed", "interrupted")
            for tile in tiles
            for attempt in tile["previousAttempts"]
        ),
        "tileCounts": {
            key: counts[key]
            for key in ("passed", "failed", "incomplete", "missing", "invalid")
        },
        "coverage": {
            "requestedColumns": total,
            "plannedScoredColumns": planned,
            "plannedFraction": planned / total,
            "measuredColumns": aggregate["measuredColumns"],
            "measuredFraction": aggregate["measuredColumns"] / total,
            "renderedColumns": sum(t.get("renderedColumns", 0) for t in tiles),
            "renderedFraction": sum(t.get("renderedColumns", 0) for t in tiles) / total,
            "pipelinePassedRenderedColumns": sum(
                t.get("renderedColumns", 0)
                for t in tiles
                if t["pipelineStatus"] == "passed" and t["launcherStatus"] == "success"
            ),
            "pipelinePassedColumns": sum(
                t["metrics"]["measuredColumns"]
                for t in tiles
                if t["pipelineStatus"] == "passed"
                and t["launcherStatus"] == "success"
                and t["metrics"]
            ),
        },
        "aggregate": {
            **aggregate,
            "groundMinY": min(low) if low else None,
            "groundMaxY": max(high) if high else None,
            "biomeColumns": dict(sorted(biomes.items())),
        },
        "comparability": comparison,
        "gallery": _gallery(tiles, max_captures),
        "tiles": tiles,
        "limits": [
            "Independent fresh worlds; no seamless cross-world state or hydraulic connectivity is asserted.",
            "Only nonoverlapping scored interiors contribute to coverage and aggregate counts.",
            "Source/reference/block/capture epochs can differ; original per-tile clocks remain linked.",
            "No terrain correctness or historical reproduction is implied by producer success.",
            "Atlas previews are bounded nearest-sampled thumbnails; full original map PNGs and per-tile legends remain linked.",
        ],
    }
    if maps:
        from survey_png import regional_png

        summary["overview"] = regional_png(
            [
                {"path": tile["_surfaceFile"], "bounds": tile["bounds"]}
                for tile in tiles
                if tile.get("renderedColumns") and tile.get("_surfaceFile")
            ],
            plan["blockBounds"],
            directory / "surface-overview.png",
            blocks_per_pixel=plan["image"]["blocksPerPixel"],
        )
        summary["overview"]["status"] = (
            "empty"
            if not summary["coverage"]["renderedColumns"]
            else "complete"
            if summary["coverage"]["renderedColumns"] == total
            else "partial"
        )
        summary["limits"].append(
            "Map-only mode retains rendered surface coverage, not detailed column extraction. Transparent overview pixels are unobserved sample locations; native source tiles retain finer detail."
        )
    for tile in tiles:
        tile.pop("_surfaceFile", None)
        for capture in tile["captures"]:
            capture.pop("_file", None)
    _atomic_text(
        directory / "survey-report.json",
        json.dumps(summary, indent=2, allow_nan=False) + "\n",
    )
    _atomic_text(directory / "report.html", _render(summary))
    _atomic_text(
        directory / "survey-report-cache.json",
        json.dumps(
            {"schemaVersion": 1, "planDigest": plan["planDigest"], "entries": cache},
            indent=2,
            allow_nan=False,
        )
        + "\n",
    )
    return summary
