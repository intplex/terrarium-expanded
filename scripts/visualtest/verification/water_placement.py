"""Bounded, read-only comparison of mapped surface water and observed blocks."""

from __future__ import annotations

import gzip
import json
import shutil
from html import escape

from visualtest.maps.raster_png import rgba_png, write_new
from visualtest.previews.bundle import (
    digest,
    filesystem_path,
    read_json,
    verify_reference,
)
from visualtest.runtime.publication import atomic_json
from visualtest.verification.water import identity as water_identity
from visualtest.verification.water.analysis import analyze_observation
from visualtest.verification.water.policy import COLORS, INTERPRETATION, POLICY_VERSION
from visualtest.verification.water.reader import load_evidence


def _reference(root, path):
    return dict(path=path.relative_to(root).as_posix(), sha256=digest(path))


def write_analysis(
    output,
    retained,
    probe_dir,
    evidence,
    request,
    receipt,
    result,
    *,
    prepared=None,
    source=None,
):
    document, original = load_evidence(retained, evidence, request, receipt)
    samples = water_identity._preview_samples(source, document["blockBounds"], prepared)
    analysis = analyze_observation(document, preview_samples=samples)
    paths, inventories = [], {}
    for key in ("sourceInventory", "modelSourceInventory"):
        ref = evidence.get(key)
        if isinstance(ref, dict):
            path = verify_reference(retained, ref)
            inventories[key] = read_json(path, max_bytes=32 * 1024 * 1024)
            paths.append(path)
        else:
            inventories[key] = None
    identity = water_identity.attribution(
        evidence,
        inventories["sourceInventory"],
        inventories["modelSourceInventory"],
        prepared,
        analysis,
    )
    columns = probe_dir / "columns.json.gz"
    shutil.copyfile(filesystem_path(original), filesystem_path(columns))
    paths.append(columns)
    joined = probe_dir / "joined-columns.json.gz"
    with filesystem_path(joined).open("xb") as stream:
        with gzip.GzipFile(fileobj=stream, mode="wb", mtime=0) as compressed:
            compressed.write(
                json.dumps(
                    dict(
                        schemaVersion=1,
                        kind="water-placement-joined-columns-v1",
                        policyVersion=POLICY_VERSION,
                        blockBounds=document["blockBounds"],
                        phase=document["phase"],
                        tick=document["tick"],
                        gameTime=document["gameTime"],
                        columns=analysis["columns"],
                    ),
                    separators=(",", ":"),
                    allow_nan=False,
                ).encode()
            )
    paths.append(joined)
    b = document["blockBounds"]
    width, height = b["maxXExclusive"] - b["minX"], b["maxZExclusive"] - b["minZ"]
    peak = (
        max(
            [
                abs(row["waterTopDelta"])
                for row in analysis["columns"]
                if row["waterTopDelta"] is not None
            ]
            or [1]
        )
        or 1
    )
    pixels, deltas = bytearray(), bytearray()
    for row in analysis["columns"]:
        pixels.extend(COLORS[row["agreement"]])
        delta = row["waterTopDelta"]
        if delta is None:
            color = (177, 90, 190, 255)
        else:
            end = (35, 121, 220) if delta > 0 else (210, 90, 40)
            color = tuple(
                round(238 + (value - 238) * min(1, abs(delta) / peak)) for value in end
            ) + (255,)
        deltas.extend(color)
    maps = (
        (
            "agreement",
            pixels,
            dict(
                colors={key: list(value) for key, value in COLORS.items()},
                units="classification",
            ),
        ),
        (
            "water-top-delta",
            deltas,
            dict(
                symmetricRange=[-peak, peak],
                units="actual minus mapped block-Y",
                missingColor="#b15abe",
            ),
        ),
    )
    for name, image, legend in maps:
        png, values = probe_dir / (name + ".png"), probe_dir / (name + ".json")
        write_new(filesystem_path(png), rgba_png(width, height, image))
        atomic_json(
            values,
            dict(
                schemaVersion=1,
                kind="water-placement-" + name,
                policyVersion=POLICY_VERSION,
                blockBounds=b,
                width=width,
                height=height,
                orientation="north-up; X east, Z south",
                **legend,
                values=[
                    row["agreement" if name == "agreement" else "waterTopDelta"]
                    for row in analysis["columns"]
                ],
            ),
        )
        paths.extend((png, values))
    selected = analysis["topDiscrepancies"][:3] or analysis["columns"][:1]
    transects = probe_dir / "transects.json"
    selected_z = list(dict.fromkeys(row["z"] for row in selected))
    atomic_json(
        transects,
        dict(
            schemaVersion=1,
            kind="water-placement-transects",
            policyVersion=POLICY_VERSION,
            orientation="X east at fixed Z",
            tick=document["tick"],
            gameTime=document["gameTime"],
            transects=[
                dict(z=z, columns=[row for row in analysis["columns"] if row["z"] == z])
                for z in selected_z
            ],
        ),
    )
    paths.append(transects)
    report = probe_dir / "report.html"
    filesystem_path(report).write_text(
        '<!doctype html><html lang="en"><meta charset="utf-8"><title>Water placement</title>'
        "<style>body{font:16px system-ui;max-width:70rem;margin:2rem auto}img{image-rendering:pixelated;max-width:100%;min-width:320px}</style>"
        "<h1>Water placement</h1><p>"
        + escape(INTERPRETATION)
        + "</p><pre>"
        + escape(json.dumps(analysis["counts"], indent=2))
        + "</pre><p>Attribution: "
        + escape(identity["status"])
        + '</p><h2>Band agreement</h2><img src="agreement.png" alt="Categorical band agreement">'
        "<p>Orange: missing water; blue: plain water; cyan: flowing water; pale blue: ice; green: waterlogging; purple: unavailable. "
        'Read the <a href="agreement.json">complete category legend</a> for all categories.</p>'
        '<h2>Actual minus mapped water top</h2><img src="water-top-delta.png" alt="Signed water top discrepancy">'
        "<p>Blue positive; orange negative; gray zero; purple unavailable. Only complete observed columns with an eligible band and plain water have a delta.</p>"
        '<p><a href="result.json">Result, denominators and top discrepancies</a> · <a href="joined-columns.json.gz">Joined rows</a> · '
        '<a href="columns.json.gz">Original intervals and scans</a> · <a href="transects.json">Example transects</a></p>'
        "<p>Follow up explicitly with <code>verify --caves</code> for bounded geometry or <code>verify --fluid-ticks N</code> for time-separated fluids. No follow-up was invoked.</p></html>",
        encoding="utf-8",
    )
    paths.append(report)
    links = [_reference(output, path) for path in paths]
    result.update(
        status=analysis["status"],
        policyVersion=POLICY_VERSION,
        counts=analysis["counts"],
        attribution=identity,
        interpretation=INTERPRETATION,
        sourceReferencePolicyVersion=evidence.get("sourceReferencePolicyVersion"),
        modelReferencePhase=evidence.get("modelReferencePhase"),
        modelReferenceClock=evidence.get("modelReferenceClock"),
        columns=_reference(output, columns),
        joinedColumns=_reference(output, joined),
        topDiscrepancies=analysis["topDiscrepancies"],
        transects=_reference(output, transects),
        evidence=result.get("evidence", []) + links,
        countSemantics=dict(
            expectedWetCells="Eligible shared-policy candidates clipped to dimension; excludes missing columns and unknown model support.",
            observedCandidateCells="Observed candidates only; expectedWetCells = observedCandidateCells + unobservedCandidateCells.",
            partition="observedCandidateCells = plainWaterCells + waterloggedCells + embeddedWaterCells + iceCells + otherFluidCells + absentCells.",
            absentPlainWaterCells="Observed candidates other than plain water; substitutes reported independently.",
            belowBandWaterCells="Observed plain water below band; descriptive, no defect claim.",
        ),
        followUps=[
            dict(
                flag="--caves", reason="Investigate bed openings with bounded geometry"
            ),
            dict(
                flag="--fluid-ticks N",
                reason="Observe changes across elapsed server ticks",
            ),
        ],
        fields={
            name: dict(units=units)
            for name, units in (
                ("agreement", "classification"),
                ("expectedWetCells", "voxels"),
                ("plainWaterCells", "voxels"),
                ("absentCells", "voxels"),
                ("waterTopDelta", "block-Y"),
                ("actualWaterTopY", "block-Y"),
                ("mappedWaterSurfaceY", "block-Y"),
                ("bedSupport", "classification"),
            )
        },
    )
    # Detailed rows live once in the lossless gzip artifact. Keeping query records
    # compact also keeps the maximum accepted scan below the reader's 32 MiB cap.
    query_links = [_reference(output, columns), _reference(output, joined)]
    result["observations"] = [
        dict(
            x=row["x"],
            z=row["z"],
            recordType="water-placement",
            worldId=result["worldId"],
            phase=result["phase"],
            clock=result["clock"],
            evidence=query_links,
            values=dict(
                agreement=row["agreement"],
                expectedWetCells=row["expectedWetCells"],
                plainWaterCells=row["plainWaterCells"],
                absentCells=row["absentCells"],
                waterTopDelta=row["waterTopDelta"],
                actualWaterTopY=row["actualWaterTopY"],
                mappedWaterSurfaceY=(row.get("mapped") or {}).get(
                    "mappedWaterSurfaceY"
                ),
                bedSupport=row["bedSupport"],
            ),
            details=dict(
                joinedColumnIndex=i, originalPreviewMatched=row["preview"] is not None
            ),
        )
        for i, row in enumerate(analysis["columns"])
        if "observed" in row
    ]
    if (
        len(json.dumps(result, indent=2, allow_nan=False).encode("utf-8"))
        > 32 * 1024 * 1024
    ):
        raise ValueError(
            "Water placement result exceeds the offline reader byte budget"
        )
    return analysis
