"""Inspect a diagnostic tile and validate its producer evidence."""

from __future__ import annotations

import json
from pathlib import Path

from visualtest.runtime.backends import verify_backend_identity

from .diagnostics import _cached_column_metrics, _identity
from .inputs import (
    BOUND_KEYS,
    LAYERS,
    _bounds,
    _bundle_file,
    _hash,
    _json,
    _png_dimensions,
    _relative_url,
)
from .map_tiles import _initial_tile, _inspect_map_tile, _not_ready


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
                from visualtest.maps.survey_png import thumbnail_png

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
