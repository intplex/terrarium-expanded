"""Inspect compact map receipts without inventing diagnostic coverage."""

from __future__ import annotations

import hashlib
from pathlib import Path

from .diagnostics import _identity
from .inputs import _area, _hash, _json, _relative_url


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
    from visualtest.surveys.execution.producer import _inspect_run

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
    from visualtest.maps.survey_png import _decode, thumbnail_png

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
