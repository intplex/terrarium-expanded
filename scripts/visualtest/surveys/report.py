"""Atlas of independent retained scenes; absent evidence never becomes ocean."""

from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from visualtest.surveys.reporting.diagnostic_tiles import _inspect_tile
from visualtest.surveys.reporting.inputs import (
    _area,
    _bundle_file,
    _hash,
    _json,
    _json_with_sha,
    _plan,
    _relative_url,
)
from visualtest.surveys.reporting.map_tiles import _initial_tile
from visualtest.surveys.reporting.presentation import (
    _atomic_text,
    _gallery,
    _previous_attempts,
    _render,
)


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
        from visualtest.maps.survey_png import regional_png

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
