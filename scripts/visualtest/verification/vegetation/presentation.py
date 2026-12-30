"""Bounded placed-vegetation evidence, derived maps and exact coordinate records."""

from __future__ import annotations

from html import escape
from typing import Any

from visualtest.maps.raster_png import rgba_png, write_new
from visualtest.previews.bundle import digest, filesystem_path
from visualtest.runtime.publication import atomic_json

from .policy import (
    CANOPY_STOPS,
    CATEGORIES,
    COLORS,
    POLICY_VERSION,
)


def canopy_color(height):
    for (lo, left), (hi, right) in zip(CANOPY_STOPS, CANOPY_STOPS[1:]):
        if height <= hi:
            ratio = max(0, (height - lo) / (hi - lo))
            return tuple(round(a + (b - a) * ratio) for a, b in zip(left, right)) + (
                255,
            )
    return CANOPY_STOPS[-1][1] + (255,)


def _reference(root, path):
    return dict(path=path.relative_to(root).as_posix(), sha256=digest(path))


def write_maps(output, probe_dir, document, summary, target):
    """Render exact cover/canopy pixels with legends and portable local links."""
    bounds = document["blockBounds"]
    width, height = (
        bounds["maxXExclusive"] - bounds["minX"],
        bounds["maxZExclusive"] - bounds["minZ"],
    )
    cover, canopy = bytearray(), bytearray()
    for row in document["columns"]:
        category = (
            "unknown" if row["unknownGround"] else row["highestPlantCategory"] or "bare"
        )
        cover.extend(COLORS[category])
        canopy.extend(
            COLORS["unknown"]
            if row["unknownGround"]
            else (
                COLORS["bare"]
                if row["canopyHeight"] is None
                else canopy_color(row["canopyHeight"])
            )
        )
    paths = [target]
    for name, pixels in (("cover", cover), ("canopy-height", canopy)):
        path = probe_dir / (name + ".png")
        write_new(filesystem_path(path), rgba_png(width, height, pixels))
        paths.append(path)
    legend: dict[str, Any] = dict(
        schemaVersion=1,
        kind="vegetation-map-legend",
        policyVersion=POLICY_VERSION,
        blockBounds=bounds,
        width=width,
        height=height,
        orientation="north-up; X east, Z south",
        pixelConvention="pixel(u,v) = block(minX+u,minZ+v); one exact column per pixel",
        cover=dict(
            path="cover.png",
            category="highest plant voxel above measured ground; precedence breaks equal-Y ties only",
            precedence=list(CATEGORIES),
            colors={
                name: "#" + bytes(color[:3]).hex() for name, color in COLORS.items()
            },
            bare="known ground with no classified plants; unmatched cover remains separately available",
            labels={
                "bare": "no classified plant (may contain unmatched cover)",
                "unknown": "unknown ground",
            },
        ),
        canopyHeight=dict(
            path="canopy-height.png",
            units="blocks",
            value="highest leaf Y minus measured ground Y",
            stops=[
                dict(height=y, color="#" + bytes(color).hex())
                for y, color in CANOPY_STOPS
            ],
            noLeaves="#" + bytes(COLORS["bare"][:3]).hex(),
            unknown="#" + bytes(COLORS["unknown"][:3]).hex(),
        ),
    )
    legend_path = probe_dir / "map-legend.json"
    atomic_json(legend_path, legend)
    paths.append(legend_path)
    report = probe_dir / "report.html"
    filesystem_path(report).write_text(
        '<!doctype html><html lang="en"><meta charset="utf-8"><title>Placed vegetation</title>'
        "<style>body{font:16px system-ui;max-width:70rem;margin:2rem auto}img{image-rendering:pixelated;max-width:100%;min-width:320px}</style>"
        "<h1>Placed vegetation</h1><p>North is up. Each pixel is one exact generated column. "
        "Canopy height is highest leaf Y minus measured ground Y. Category overlaps remain in the retained rows and coordinate lookup.</p>"
        "<p>Leaf cover: "
        + escape(str(summary["counts"]["leafColumns"]))
        + "/"
        + escape(str(summary["counts"]["knownGroundColumns"]))
        + " columns with known ground.</p>"
        '<figure><img src="cover.png" alt="Highest plant category"><figcaption>Highest plant category</figcaption></figure>'
        "<p>"
        + " Ã‚Â· ".join(
            '<span style="background:'
            + color
            + '">&nbsp;&nbsp;</span> '
            + escape(legend["cover"]["labels"].get(name, name))
            for name, color in legend["cover"]["colors"].items()
        )
        + "</p>"
        '<figure><img src="canopy-height.png" alt="Canopy height in blocks"><figcaption>Canopy height in blocks; beige: no leaves, purple: unknown ground.</figcaption></figure>'
        "<p>"
        + " Ã‚Â· ".join(
            '<span style="background:#'
            + bytes(color).hex()
            + '">&nbsp;&nbsp;</span> '
            + str(y)
            + " blocks"
            for y, color in CANOPY_STOPS
        )
        + "</p>"
        '<p><a href="map-legend.json">Exact map legend</a> Ã‚Â· <a href="columns.json.gz">Lossless columns and resolved classification policy</a> Ã‚Â· <a href="result.json">Counts and coordinate observations</a></p>'
        "<p>Coordinate lookup: <code>python scripts/visualtest/cli.py inspect BUNDLE --probe vegetation --at X Z</code>. "
        "Measurements cannot identify individual trees or the origin of placed logs.</p></html>",
        encoding="utf-8",
    )
    paths.append(report)
    links = [_reference(output, path) for path in paths]
    return links
