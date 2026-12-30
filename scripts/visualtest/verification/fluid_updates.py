"""Bounded exact endpoint comparison of ordinary Minecraft fluid simulation."""

from __future__ import annotations

import csv
import gzip
import io
import json
import shutil
from html import escape

from visualtest.maps.raster_png import rgba_png, write_new
from visualtest.previews.bundle import (
    digest,
    filesystem_path,
)
from visualtest.runtime.publication import atomic_json
from visualtest.verification.fluids.intervals import compare_observations
from visualtest.verification.fluids.policy import (
    INTERPRETATION,
    MAX_COMPRESSED_BYTES,
    MAX_DECODED_BYTES,
    POLICY_VERSION,
    STATE_FIELDS,
)
from visualtest.verification.fluids.reader import load_evidence


def _reference(root, path):
    return dict(path=path.relative_to(root).as_posix(), sha256=digest(path))


def _json_gzip(path, document):
    # Streaming avoids a second full serialized copy of the exact coordinate
    # inventory while both endpoint documents are still retained in memory.
    decoded = 0
    with (
        filesystem_path(path).open("xb") as raw,
        gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as stream,
    ):
        encoder = json.JSONEncoder(
            sort_keys=True, separators=(",", ":"), allow_nan=False
        )
        for text in encoder.iterencode(document):
            content = text.encode("utf-8")
            decoded += len(content)
            if decoded > MAX_DECODED_BYTES:
                raise ValueError(
                    "Fluid derived coordinate records exceed the decoded byte budget"
                )
            stream.write(content)
    if filesystem_path(path).stat().st_size > MAX_COMPRESSED_BYTES:
        raise ValueError(
            "Fluid derived coordinate records exceed the compressed byte budget"
        )


def write_analysis(output, retained, probe_dir, evidence, request, receipt, result):
    """Pin snapshots, derive exact changes and publish a signed column map."""
    initial, final, sources = load_evidence(retained, evidence, request, receipt)
    analysis = compare_observations(
        initial,
        final,
        requested_ticks=request["fluidTicks"],
        coverage=evidence["coverage"],
    )
    paths, snapshots = [], {}
    for label, source in sources.items():
        path = probe_dir / (label + ".json.gz")
        with (
            filesystem_path(path).open("xb") as target,
            filesystem_path(source).open("rb") as stream,
        ):
            shutil.copyfileobj(stream, target)
        if digest(path) != evidence["snapshots"][label]["sha256"]:
            raise ValueError("Fluid snapshot changed during publication")
        paths.append(path)
        snapshots[label] = _reference(output, path)
    changes_path = probe_dir / "changes.json.gz"
    _json_gzip(
        changes_path,
        dict(
            schemaVersion=1,
            kind="fluid-update-coordinate-changes",
            policyVersion=POLICY_VERSION,
            initialTick=initial["tick"],
            finalTick=final["tick"],
            changes=analysis["changes"],
        ),
    )
    paths.append(changes_path)
    csv_path = probe_dir / "changes.csv.gz"
    with (
        filesystem_path(csv_path).open("xb") as raw,
        gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as zipped,
    ):
        with io.TextIOWrapper(zipped, encoding="utf-8", newline="") as text:
            writer = csv.writer(text)
            writer.writerow(
                ["x", "y", "z", "coverage", "transitions"]
                + [
                    side + "." + key
                    for side in ("before", "after")
                    for key in STATE_FIELDS
                ]
            )
            for row in analysis["changes"]:
                writer.writerow(
                    [
                        row["x"],
                        row["y"],
                        row["z"],
                        row["coverage"],
                        ";".join(row["transitions"]),
                    ]
                    + [
                        row[side][key]
                        for side in ("before", "after")
                        for key in STATE_FIELDS
                    ]
                )
    paths.append(csv_path)
    bounds = initial["blockBounds"]
    width, height = (
        bounds["maxXExclusive"] - bounds["minX"],
        bounds["maxZExclusive"] - bounds["minZ"],
    )
    peak = (
        max(
            [
                abs(row["wetCellDelta"])
                for row in analysis["columns"]
                if row["wetCellDelta"] is not None
            ]
            or [1]
        )
        or 1
    )
    pixels = bytearray()
    for row in analysis["columns"]:
        delta = row["wetCellDelta"]
        if delta is None:
            color = (177, 90, 190, 255)
        elif delta == 0:
            color = (238, 238, 238, 255)
        else:
            fraction = min(1.0, abs(delta) / peak)
            endpoint = (35, 121, 220) if delta > 0 else (210, 90, 40)
            color = tuple(
                round(238 + (value - 238) * fraction) for value in endpoint
            ) + (255,)
        pixels.extend(color)
    image = probe_dir / "wet-cell-change.png"
    write_new(filesystem_path(image), rgba_png(width, height, pixels))
    paths.append(image)
    values = probe_dir / "wet-cell-change.json"
    atomic_json(
        values,
        dict(
            schemaVersion=1,
            kind="fluid-update-wet-cell-map",
            policyVersion=POLICY_VERSION,
            blockBounds=bounds,
            width=width,
            height=height,
            units="final minus initial wet voxels per column",
            orientation="north-up; X east, Z south",
            symmetricRange=[-peak, peak],
            colors=dict(
                positive="#2379dc",
                negative="#d25a28",
                zero="#eeeeee",
                unresolved="#b15abe",
            ),
            columns=analysis["columns"],
        ),
    )
    paths.append(values)
    report = probe_dir / "report.html"
    filesystem_path(report).write_text(
        '<!doctype html><html lang="en"><meta charset="utf-8"><title>Fluid updates</title>'
        "<style>body{font:16px system-ui;max-width:70rem;margin:2rem auto}img{image-rendering:pixelated;max-width:100%;min-width:320px}</style>"
        "<h1>Fluid updates</h1><p>"
        + escape(INTERPRETATION)
        + "</p><p>"
        + escape(str(analysis["actualTickDelta"]))
        + " elapsed server ticks; "
        + escape(str(analysis["counts"]["changedEndpointVoxels"]))
        + " observed changed endpoint voxels.</p>"
        '<img src="wet-cell-change.png" alt="Signed wet-cell count change, north up">'
        "<p>Blue: more wet cells; orange: fewer; gray: zero net change; purple: unresolved coverage. "
        "Zero net change can include fluid replacements and motion.</p>"
        '<p><a href="wet-cell-change.json">Exact per-column values</a> · '
        '<a href="changes.csv.gz">Exact changed coordinates (gzip CSV)</a> · '
        '<a href="changes.json.gz">Lossless changes</a> · <a href="initial.json.gz">Initial snapshot</a> · '
        '<a href="final.json.gz">Final snapshot</a> · <a href="result.json">Result</a></p></html>',
        encoding="utf-8",
    )
    paths.append(report)
    links = [_reference(output, path) for path in paths]
    result.update(
        status=analysis["status"],
        policyVersion=POLICY_VERSION,
        requestedTickDelta=analysis["requestedTickDelta"],
        actualTickDelta=analysis["actualTickDelta"],
        initialTick=analysis["initialTick"],
        finalTick=analysis["finalTick"],
        initialGameTime=analysis["initialGameTime"],
        finalGameTime=analysis["finalGameTime"],
        coverage=analysis["coverage"],
        transitions=analysis["transitions"],
        unresolvedTransitions=analysis["unresolvedTransitions"],
        counts=analysis["counts"],
        transitionSemantics=analysis["transitionSemantics"],
        interpretation=INTERPRETATION,
        snapshots=snapshots,
        changes=_reference(output, changes_path),
        map=_reference(output, values),
        evidence=result.get("evidence", []) + links,
        fields=dict(
            wetCellDelta=dict(units="voxels"),
            changedVoxels=dict(units="voxels"),
            coverage=dict(units="classification"),
        ),
    )
    clock = dict(
        startTick=initial["tick"],
        endTick=final["tick"],
        startGameTime=initial["gameTime"],
        endGameTime=final["gameTime"],
    )
    result["observations"] = [
        dict(
            x=row["x"],
            z=row["z"],
            recordType="fluid-interval",
            worldId=result["worldId"],
            phase=result["phase"],
            clock=clock,
            values=dict(
                wetCellDelta=row["wetCellDelta"],
                changedVoxels=row["changedVoxels"],
                coverage="complete" if row["complete"] else "unresolved",
            ),
            details=dict(
                pairedVoxels=row["pairedVoxels"],
                observedWetCellDelta=row["observedWetCellDelta"],
            ),
            evidence=links,
        )
        for row in analysis["columns"]
    ]
    return analysis
