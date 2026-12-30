"""Orchestrate independent offline parity with strict attribution and durable outcomes."""

from __future__ import annotations

import sqlite3
import tempfile
import time
import uuid
from contextlib import closing
from pathlib import Path

from visualtest.analysis.comparison import read_comparison_bundle
from visualtest.previews.bundle import (
    bundle_path,
    digest,
    filesystem_path,
)
from visualtest.runtime.publication import atomic_json

from .inputs import (
    _consume,
    _intersection,
    _load_run,
    _preview_points,
    _reference,
    _validate_clocks,
)
from .model import _compare
from .report import _report
from .schema import SOURCE_POLICIES


def run_parity(preview: Path, run: Path, output: Path) -> int:
    """Publish independent evidence: 0 exact, 1 invalid, 2 unresolved, 3 mismatch."""
    started = time.monotonic()
    output = Path(output).resolve()
    if any(output.is_relative_to(Path(parent).resolve()) for parent in (preview, run)):
        raise ValueError("Parity output must be independent of both input bundles")
    filesystem_path(output).mkdir(parents=True, exist_ok=False)
    summary = {
        "schemaVersion": 1,
        "kind": "preview-parity",
        "id": "parity-" + uuid.uuid4().hex,
        "status": "failed",
        "exitCode": 1,
        "classification": "descriptive",
    }
    try:
        parent = read_comparison_bundle(Path(preview))
        run = Path(run).resolve(strict=True)
        if output.resolve().is_relative_to(
            parent.root
        ) or output.resolve().is_relative_to(run):
            raise ValueError("Parity output must be independent of both input bundles")
        manifest, results, launcher, bounds, records, pins = _load_run(run)
        footprint = _intersection(parent.grid["blockBounds"], bounds)
        summary.update(
            parent={
                "id": parent.index["id"],
                "kind": parent.index["kind"],
                "indexSha256": parent.index_sha256,
            },
            run={
                "id": manifest["runId"],
                "path": str(run),
                "metadataSha256": pins["manifest.json"],
            },
            blockBounds=footprint or bounds,
            scoredBlockBounds=footprint,
            previewSampling=parent.grid,
            samplingPolicy="exact-retained-coordinates-in-scored-overlap-v1",
            seed=parent.index.get("seed"),
            provenanceScope="preview-generation-versus-post-generation-production-reference-replay",
        )
        (output / "inputs").mkdir()
        receipt = output / "inputs/diagnostic-inputs.json"
        atomic_json(
            receipt,
            {
                "runId": manifest["runId"],
                "root": str(run),
                "artifacts": pins,
                "previewRoot": str(parent.root),
                "previewIndexSha256": parent.index_sha256,
            },
        )
        source_meta, columns_meta = {}, {}
        with tempfile.TemporaryDirectory(prefix=".parity-join-", dir=output) as scratch:
            with closing(sqlite3.connect(str(Path(scratch) / "points.sqlite"))) as db:
                db.execute(
                    "CREATE TABLE points (x INTEGER,z INTEGER,preview TEXT,source TEXT,placed TEXT,PRIMARY KEY(x,z)) WITHOUT ROWID"
                )
                planned, retained = _preview_points(db, parent, footprint)
                source_count = _consume(
                    db,
                    bundle_path(run, "data/source-samples.json.gz"),
                    bounds,
                    "source",
                    source_meta,
                )
                column_count = _consume(
                    db,
                    bundle_path(run, "data/columns.json.gz"),
                    bounds,
                    "placed",
                    columns_meta,
                )
                source_meta["investigationInputs"] = records.get(
                    "data/investigation-inputs.json", {}
                )
                diagnostic_meta = records.get("data/diagnostics.json", columns_meta)
                for label, record in (
                    ("source", source_meta),
                    ("columns", columns_meta),
                    ("investigation", source_meta["investigationInputs"]),
                    ("diagnostics", diagnostic_meta),
                ):
                    _validate_clocks(record, label)
                source_meta.setdefault(
                    "snapshotGameTime",
                    source_meta["investigationInputs"].get("snapshotGameTime"),
                )
                for key in (
                    "extractionPolicyVersion",
                    "bounds",
                    "snapshotTick",
                    "snapshotGameTime",
                ):
                    if (
                        key in diagnostic_meta
                        and key in columns_meta
                        and diagnostic_meta[key] != columns_meta[key]
                    ):
                        raise ValueError(
                            "Block diagnostic metadata disagrees with column stream: "
                            + key
                        )
                for key in ("snapshotTick", "snapshotGameTime"):
                    if (
                        key in source_meta["investigationInputs"]
                        and key in source_meta
                        and source_meta[key] != source_meta["investigationInputs"][key]
                    ):
                        raise ValueError(
                            "Source clock disagrees with investigation metadata: " + key
                        )
                source_meta["diagnostics"] = diagnostic_meta
                from visualtest.analysis.parity_identity import assess_identity

                identity = assess_identity(
                    parent, run, manifest, results, launcher, source_meta
                )
                supported = source_meta.get("policyVersion") in SOURCE_POLICIES
                if not supported:
                    identity["status"] = "uncontrolled"
                    identity.setdefault("reasons", []).append(
                        "Unsupported historical source-reference policy: "
                        + str(source_meta.get("policyVersion"))
                    )
                summary["identity"] = identity
                summary["classification"] = (
                    "controlled" if identity["status"] == "matched" else "descriptive"
                )
                area = (bounds["maxXExclusive"] - bounds["minX"]) * (
                    bounds["maxZExclusive"] - bounds["minZ"]
                )
                total = parent.grid["width"] * parent.grid["height"]
                summary["support"] = {
                    "plannedSamples": planned,
                    "retainedSamples": retained,
                    "previewSamplesOutsideFootprint": total - planned,
                    "diagnosticColumns": source_count,
                    "missingDiagnosticColumns": area - source_count,
                    "observedBlockColumns": column_count,
                    "missingBlockColumns": area - column_count,
                    "diagnosticFootprint": bounds,
                    "sourceReferencePolicy": source_meta.get("policyVersion"),
                    "columnExtractionPolicy": columns_meta.get(
                        "extractionPolicyVersion"
                    ),
                }
                overlap_area = (
                    (footprint["maxXExclusive"] - footprint["minX"])
                    * (footprint["maxZExclusive"] - footprint["minZ"])
                    if footprint
                    else 0
                )
                summary["support"]["unsampledBlockPositions"] = overlap_area - planned
                _compare(
                    db,
                    output,
                    summary,
                    _reference(output, receipt),
                    source_meta,
                    diagnostic_meta,
                    supported,
                )
        for name, expected in pins.items():
            if digest(bundle_path(run, name)) != expected:
                raise ValueError("Diagnostic evidence changed during parity: " + name)
        if digest(bundle_path(parent.root, "preview.json")) != parent.index_sha256:
            raise ValueError("Preview index changed during parity")
        model = summary["model"]
        controlled = summary["identity"]["status"] == "matched"
        if not controlled:
            status, code = "incomparable", 2
        elif not planned or model["missing"] or model["degraded"]:
            status, code = "incomplete", 2
        elif model["mismatched"]:
            status, code = "mismatched", 3
        else:
            status, code = "passed", 0
        model["policySupported"] = supported
        model["status"] = (
            "incomplete"
            if not supported
            else "mismatched"
            if model["mismatched"]
            else "incomplete"
            if not planned or model["missing"] or model["degraded"]
            else "exact"
        )
        summary.update(
            status=status,
            exitCode=code,
            components={
                "modelEquality": model["status"],
                "sourceIdentity": summary["identity"]["status"],
                "placement": summary["placement"]["status"],
            },
        )
    except (OSError, ValueError, sqlite3.Error, UnicodeError) as error:
        summary.update(status="failed", exitCode=1, error=str(error))
    summary["wallTimeSeconds"] = time.monotonic() - started
    _report(output, summary)
    return summary["exitCode"]
