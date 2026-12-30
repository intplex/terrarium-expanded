"""Bounded, read-only comparison of two pre-probe aquifer fluid observations.

Direction is always enabled minus disabled. Missing runs never mean dry cells.
This experiment has a narrowly scoped identity policy of its own; it does not
relax the ordinary identical-input preview comparison."""

from __future__ import annotations

import gzip
import json
from pathlib import Path

from visualtest.maps.raster_png import rgba_png, write_new
from visualtest.previews.bundle import digest, filesystem_path
from visualtest.verification.aquifer.intervals import compare_observations
from visualtest.verification.aquifer.policy import METRICS, POLICY_VERSION


def _json_new(path, document, *, compressed=False):
    encoder = json.JSONEncoder(
        ensure_ascii=True, allow_nan=False, separators=(",", ":")
    )
    with filesystem_path(path).open("xb") as stream:
        if compressed:
            with gzip.GzipFile(fileobj=stream, mode="wb", mtime=0) as zipped:
                for piece in encoder.iterencode(document):
                    zipped.write(piece.encode("utf-8"))
        else:
            for piece in encoder.iterencode(document):
                stream.write(piece.encode("utf-8"))


def write_analysis(primary, control, output, *, primary_identity, control_identity):
    """Retain exact spans and signed north-up per-column maps with explicit gaps."""
    result = compare_observations(
        primary,
        control,
        primary_identity=primary_identity,
        control_identity=control_identity,
    )
    output = Path(output)
    filesystem_path(output).mkdir(parents=True, exist_ok=True)
    changed = result.pop("changedIntervals")
    columns = result.pop("columns")
    common = dict(
        schemaVersion=1,
        policyVersion=POLICY_VERSION,
        direction=result["direction"],
        blockBounds=result["blockBounds"],
        minY=result["minY"],
        maxYExclusive=result["maxYExclusive"],
        controlled=result["controlled"],
    )
    paths = []
    exact = output / "changed-intervals.json.gz"
    _json_new(
        exact,
        dict(
            common,
            kind="aquifer-changed-intervals",
            palette=result["palette"],
            intervalFields=[
                "minY",
                "maxYExclusive",
                "disabledState",
                "enabledState",
                "modeledBedRelation",
            ],
            columns=changed,
        ),
        compressed=True,
    )
    paths.append(exact)
    signed = output / "column-changes.json.gz"
    _json_new(
        signed,
        dict(
            common,
            kind="aquifer-column-changes",
            units="enabled minus disabled block cells",
            metrics=list(METRICS),
            columns=columns,
            excluded=result["excluded"],
        ),
        compressed=True,
    )
    paths.append(signed)
    b = result["blockBounds"]
    width, height = b["maxXExclusive"] - b["minX"], b["maxZExclusive"] - b["minZ"]
    legends = []
    for metric in METRICS:
        pixels = bytearray(width * height * 4)
        scale = max([abs(c["delta"][metric]) for c in columns] + [1])
        for column in columns:
            # A partly excluded column cannot claim a complete signed total.
            if column["excludedCells"]:
                continue
            value = column["delta"][metric]
            strength = round(220 * abs(value) / scale)
            color = (
                (255 - strength, 255 - strength, 255, 255)
                if value > 0
                else (255, 255 - strength, 255 - strength, 255)
            )
            offset = ((column["z"] - b["minZ"]) * width + column["x"] - b["minX"]) * 4
            pixels[offset : offset + 4] = bytes(color)
        path = output / f"delta-{metric}.png"
        write_new(filesystem_path(path), rgba_png(width, height, pixels))
        paths.append(path)
        legends.append(
            dict(
                metric=metric,
                path=path.name,
                minimum=-scale,
                maximum=scale,
                negative="#ff2323",
                zero="#ffffff",
                positive="#2323ff",
                excluded="transparent",
            )
        )
    legend = output / "map-legend.json"
    _json_new(
        legend,
        dict(
            common,
            kind="aquifer-map-legend",
            orientation="north-up; X east, Z south",
            units="block cells per column",
            maps=legends,
        ),
    )
    paths.append(legend)
    result.update(
        evidence=[dict(path=p.name, sha256=digest(p)) for p in paths],
        maps=legends,
        changedIntervals=dict(path=exact.name, sha256=digest(exact)),
        columnChanges=dict(path=signed.name, sha256=digest(signed)),
        fields=dict(
            deltaWaterCells=dict(units="block-cells"),
            deltaLavaCells=dict(units="block-cells"),
            changedFluidCells=dict(units="block-cells"),
            unchangedWetCells=dict(units="block-cells"),
        ),
        observations=[
            dict(
                x=c["x"],
                z=c["z"],
                deltaWaterCells=None if c["excludedCells"] else c["delta"]["water"],
                deltaLavaCells=None if c["excludedCells"] else c["delta"]["lava"],
                changedFluidCells=c["changedFluidCells"],
                unchangedWetCells=c["unchangedWetCells"],
                validCells=c["validCells"],
                excludedCells=c["excludedCells"],
            )
            for c in columns
        ],
    )
    return result
