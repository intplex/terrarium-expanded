"""Verified publication operations for verification."""

from __future__ import annotations

import json
import time
from html import escape
from pathlib import Path
from typing import Any

from visualtest.previews.bundle import filesystem_path, integer, verify_reference
from visualtest.runtime.publication import atomic_json

from .paths import _reference
from .policy import PHASE


def _write_report(output, index):
    rows = "".join(
        f"<tr><td>{escape(name)}</td><td>{escape(record['status'])}</td><td>"
        + (
            f'<a href="{escape(record["result"]["path"], quote=True)}">Result</a>'
            if "result" in record
            else ""
        )
        + " ".join(
            f'<a href="{escape(item["path"], quote=True)}">{escape(Path(item["path"]).name)}</a>'
            for item in record.get("evidence", [])
        )
        + "</td></tr>"
        for name, record in index["probes"].items()
    )
    failures = "".join(f"<li>{escape(message)}</li>" for message in index["failures"])
    links = "".join(
        f'<li><a href="{escape(item["path"], quote=True)}">{escape(item["path"])}</a></li>'
        for world in index["worlds"]
        for item in world.get("artifacts", [])
    )
    filesystem_path(output / "report.html").write_text(
        '<!doctype html><html lang="en"><meta charset="utf-8"><title>Minecraft verification</title>'
        "<style>body{font:16px system-ui;max-width:72rem;margin:2rem auto;padding:1rem}td{padding:.4rem}</style>"
        f"<h1>Minecraft verification: {escape(index['status'])}</h1><p>{escape(index['id'])}</p>"
        "<p>Observed blocks, preview source samples and Squaremap have separate phases. "
        "Missing observations are unobserved. This runner does not certify geographic truth.</p>"
        f"<pre>{escape(json.dumps(index['cost'], indent=2))}</pre><table>{rows}</table><ul>{failures}</ul>"
        '<p><a href="verification.json">Lossless index</a></p>'
        "<p>Saved worlds and source cache bytes remain in disposable build directories. "
        "The pinned evidence below remains available after a build clean.</p>"
        f"<details><summary>Retained original evidence</summary><ul>{links}</ul></details></html>",
        encoding="utf-8",
    )


def _analyze_caves(output, retained, probe_dir, evidence, request, receipt, result):
    """Verify the immutable capture before deriving any geometric claims."""
    from visualtest.verification.cave_drainage import write_analysis
    from visualtest.verification.caves.volume import load_volume

    budget = request["caves"]
    if (
        type(evidence.get("schemaVersion")) is not int
        or evidence.get("schemaVersion") != 1
        or evidence.get("kind") != "cave-volume-evidence"
        or evidence.get("policyVersion") != "cave-volume-v1"
    ):
        raise ValueError("Unsupported cave voxel evidence")
    for key in (
        "blockBounds",
        "observedBounds",
        "haloChunks",
        "minY",
        "maxYExclusive",
        "voxelCount",
        "columnCount",
    ):
        if evidence.get(key) != budget[key]:
            raise ValueError(f"Cave capture differs from preflight: {key}")
    if any(evidence.get(key) != receipt[key] for key in ("tick", "gameTime")):
        raise ValueError("Cave capture clock differs from the common snapshot")
    reference = evidence.get("volume")
    if (
        not isinstance(reference, dict)
        or reference.get("path") != "verification/caves/volume.json.gz"
    ):
        raise ValueError("Cave capture requires its retained voxel runs")
    integer(
        reference.get("bytes"),
        "cave compressed bytes",
        1,
        budget["limits"]["maxCompressedBytes"],
    )
    integer(
        reference.get("decodedBytes"),
        "cave decoded bytes",
        1,
        budget["limits"]["maxDecodedBytes"],
    )
    path = verify_reference(retained, reference)
    if filesystem_path(path).stat().st_size != reference["bytes"]:
        raise ValueError("Cave compressed length differs from its receipt")
    volume = load_volume(
        path,
        expected_sha256=reference["sha256"],
        expected_bounds=budget["blockBounds"],
        expected_tick=receipt["tick"],
    )
    if volume.decoded_bytes != reference["decodedBytes"]:
        raise ValueError("Cave decoded length differs from its receipt")
    for key in ("blockBounds", "observedBounds", "haloChunks", "minY", "maxYExclusive"):
        if volume.metadata.get(key) != budget[key]:
            raise ValueError(f"Cave voxel header differs from preflight: {key}")
    if volume.metadata.get("gameTime") != receipt["gameTime"]:
        raise ValueError("Cave voxel game time differs from the common snapshot")
    voxel_reference = _reference(output, path)
    analysis = write_analysis(volume, probe_dir, voxel_reference=voxel_reference)
    links = [voxel_reference]
    for item in analysis.get("evidence", []):
        derived = verify_reference(probe_dir, item)
        links.append(_reference(output, derived))
    result.update(
        status="partial" if analysis["status"] == "incomplete" else "complete",
        policyVersion=analysis["policyVersion"],
        outcome=analysis["outcome"],
        counts=analysis["counts"],
        findings=analysis["findings"],
        search=analysis["search"],
        pathReplay=analysis["pathReplay"],
        interpretation=analysis["interpretation"],
        evidence=result["evidence"] + links,
        fields={
            "bedStatus": {"units": "classification"},
            "routeObserved": {"units": "boolean"},
            "mappedWaterSurfaceY": {"units": "block-Y"},
            "effectiveSolidTopY": {"units": "block-Y"},
        },
    )
    result["policy"] = dict(
        result["policy"],
        caveGeometry="Face-adjacent air and plain water with empty collision only; bounded geometric connectivity does not establish flow, water loss, generation phase or global containment.",
        initialHead="min(observed surface source Y, mapped head Y)",
        headPropagation="Lower at mapped water surfaces; dry roofs limit local passage only.",
    )
    result["observations"] = [
        dict(
            column,
            recordType="cave-path",
            worldId=result["worldId"],
            phase=result["phase"],
            clock=result["clock"],
            evidence=links,
        )
        for column in analysis["columns"]
    ]


def publish_observations(
    output, retained, prepared, source, request, receipt, identifier, run_id, index
):
    """Validate and publish each requested observer without hiding its lifecycle."""
    for name in request["probes"]:
        record = receipt["probes"][name]
        if not isinstance(record, dict) or record.get("status") not in (
            "complete",
            "partial",
            "failed",
        ):
            raise ValueError(f"Invalid observer outcome for {name}")
        if (
            record.get("phase") != PHASE
            or record.get("tick") != receipt["tick"]
            or record.get("gameTime") != receipt["gameTime"]
        ):
            raise ValueError(
                f"Observer {name} clock or phase differs from common snapshot"
            )
        if record["status"] == "complete" and not isinstance(
            record.get("evidence"), dict
        ):
            raise ValueError(f"Observer {name} omitted its measurement evidence")
        result: dict[str, Any] = dict(
            schemaVersion=1,
            kind="terrain-probe-result",
            id=identifier + ":" + name,
            probe=name,
            status=record["status"],
            worldId=run_id,
            phase=PHASE,
            clock={"tick": receipt["tick"], "gameTime": receipt["gameTime"]},
            blockBounds=prepared["blockBounds"],
            inputHashes=prepared["inputHashes"],
            policy=index["policy"],
            fields={},
            observations=[],
            findings=record.get("evidence", {}),
            counts={
                "valid": 0,
                "excluded": prepared["cost"]["scoredColumns"],
                "denominator": "block positions; lifecycle observers do not measure columns",
            },
            evidence=[_reference(output, retained / "verification-observations.json")],
        )
        if "error" in record:
            result["error"] = record["error"]
        probe_dir = output / "probes" / name
        filesystem_path(probe_dir).mkdir(parents=True)
        if name == "caves" and record["status"] == "complete":
            _analyze_caves(
                output,
                retained,
                probe_dir,
                record["evidence"],
                request,
                receipt,
                result,
            )
        if name in ("vegetation", "structures") and record["status"] == "complete":
            if name == "vegetation":
                from visualtest.verification.vegetation_report import write_analysis
            else:
                from visualtest.verification.structures import write_analysis

            write_analysis(
                output,
                retained,
                probe_dir,
                record["evidence"],
                request,
                receipt,
                result,
            )
        if name == "fluid-updates" and record["status"] in ("complete", "partial"):
            from visualtest.verification.fluid_updates import write_analysis

            write_analysis(
                output,
                retained,
                probe_dir,
                record["evidence"],
                request,
                receipt,
                result,
            )
        if name == "water-placement" and record["status"] == "complete":
            from visualtest.verification.water_placement import write_analysis

            write_analysis(
                output,
                retained,
                probe_dir,
                record["evidence"],
                request,
                receipt,
                result,
                prepared=prepared,
                source=source,
            )
        atomic_json(probe_dir / "result.json", result)
        index["probes"][name] = {
            "status": result["status"],
            "result": _reference(output, probe_dir / "result.json"),
        }
        if name in (
            "water-placement",
            "caves",
            "vegetation",
            "structures",
            "fluid-updates",
        ):
            index["probes"][name]["evidence"] = result["evidence"]


def finalize_single(
    output, index, prepared, probes, identifier, run_id, world, started
):
    """Retain missing-probe failures and publish a terminal attempt journal."""
    for name in probes:
        if "result" in index["probes"][name]:
            continue
        result: dict[str, Any] = dict(
            schemaVersion=1,
            kind="terrain-probe-result",
            id=identifier + ":" + name,
            probe=name,
            status="failed",
            fields={},
            observations=[],
            findings={},
            counts={
                "valid": 0,
                "excluded": prepared["cost"]["scoredColumns"],
                "denominator": "requested columns; no observation received",
            },
            error="; ".join(index["failures"]) or "Observation was not received",
        )
        probe_dir = output / "probes" / name
        result.update(
            blockBounds=prepared["blockBounds"],
            inputHashes=prepared["inputHashes"],
            policy=index["policy"],
            phase="not-observed",
            clock=None,
        )
        filesystem_path(probe_dir).mkdir(parents=True, exist_ok=True)
        atomic_json(probe_dir / "result.json", result)
        index["probes"][name] = {
            "status": "failed",
            "result": _reference(output, probe_dir / "result.json"),
        }
    index["wallTimeSeconds"] = time.monotonic() - started
    index["components"] = {
        "measurements": (
            "complete"
            if all(index["probes"][name]["status"] == "complete" for name in probes)
            else "failed"
        ),
        "worldLifecycle": world["status"],
    }
    _write_report(output, index)
    atomic_json(output / "verification.json", index)
    atomic_json(
        output / "status.json",
        dict(
            schemaVersion=1,
            kind="verification-attempt-status",
            id=identifier,
            status=index["status"],
            failures=index["failures"],
            runId=run_id,
            runtimePath=world["runtimePath"],
        ),
    )
