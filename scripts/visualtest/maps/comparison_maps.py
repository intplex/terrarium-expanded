"""Lossless comparison planes, aligned raster images and transition tables."""

from __future__ import annotations

import csv
import gzip
import hashlib
import io
import re
import struct
from typing import Any

from visualtest.maps.map_viewer import _write, script_json
from visualtest.maps.raster_png import rgba_png
from visualtest.previews.bundle import (
    MAX_REGIONAL_SAMPLES,
    SPACINGS,
    digest,
    filesystem_path,
    regional_bounds,
)

NUMERIC_COLOURS = ((33, 102, 172), (247, 247, 247), (178, 24, 43))
PALETTE = "comparison-symmetric-diverging-v1"


def _json(output, relative, document):
    _write(output / relative, (script_json(document) + "\n").encode("utf-8"))
    return {"path": relative, "sha256": digest(output / relative)}


def _slug(name):
    return re.sub(r"([a-z0-9])([A-Z])", r"\1-\2", name).lower().replace("_", "-")


def _validated(grid, planes, validity):
    bounds = regional_bounds(grid["blockBounds"])
    width, height, spacing = grid["width"], grid["height"], grid["blocksPerPixel"]
    if (
        any(type(value) is not int or value < 1 for value in (width, height, spacing))
        or spacing not in SPACINGS
        or width * height > MAX_REGIONAL_SAMPLES
        or width != (bounds["maxXExclusive"] - bounds["minX"] + spacing - 1) // spacing
        or height != (bounds["maxZExclusive"] - bounds["minZ"] + spacing - 1) // spacing
    ):
        raise ValueError(
            "Comparison product grid differs from bounds or exceeds its budget"
        )
    if not isinstance(planes, dict) or not 1 <= len(planes) <= 16:
        raise ValueError("Comparison products require between one and 16 fields")
    fields, slugs = {}, set()
    for name, plane in planes.items():
        if not isinstance(name, str) or not re.fullmatch(
            r"[A-Za-z][A-Za-z0-9_-]{0,63}", name
        ):
            raise ValueError("Unsafe comparison field name")
        slug = _slug(name)
        if slug in slugs:
            raise ValueError("Comparison layer names collide")
        slugs.add(slug)
        field = dict(plane) if isinstance(plane, dict) else {"values": plane}
        field.setdefault("kind", "numeric")
        field.setdefault(
            "units", "blocks" if field["kind"] == "numeric" else "transition-index"
        )
        values, codes = field["values"], validity[name]
        if len(values) != width * height or len(codes) != width * height:
            raise ValueError("Comparison plane length differs from its grid")
        if any(type(code) is not int or code not in (0, 1, 2) for code in codes):
            raise ValueError("Comparison plane validity must be 0, 1 or 2")
        if field["kind"] not in ("numeric", "categorical"):
            raise ValueError("Comparison plane kind must be numeric or categorical")
        dictionary = field.get("dictionary")
        if field["kind"] == "categorical" and (
            not isinstance(dictionary, list)
            or not 0 <= len(dictionary) <= 65536
            or any(
                not isinstance(value, str) or len(value) > 2048 for value in dictionary
            )
            or len(set(dictionary)) != len(dictionary)
        ):
            raise ValueError(
                "Categorical comparisons require a bounded unique dictionary"
            )
        for value, code in zip(values, codes):
            if code != 1:
                continue
            if type(value) is not int or not -(1 << 63) <= value < 1 << 63:
                raise ValueError(
                    "Comparison values require lossless signed integer deltas"
                )
            if (
                isinstance(dictionary, list)
                and field["kind"] == "categorical"
                and not 0 <= value < len(dictionary)
            ):
                raise ValueError(
                    "Comparison transition index is outside its dictionary"
                )
        unchanged = field.get("unchangedCodes", [])
        if (
            isinstance(dictionary, list)
            and field["kind"] == "categorical"
            and any(
                type(code) is not int or not 0 <= code < len(dictionary)
                for code in unchanged
            )
        ):
            raise ValueError("Comparison unchanged code is outside its dictionary")
        field["validity"], field["slug"] = codes, slug
        fields[name] = field
    return bounds, fields


def _plane(output, relative, values, validity, width, primitive) -> dict[str, Any]:
    """Canonical invalid payloads and deterministic gzip, emitted by row."""
    format_code, size = {"int64": ("q", 8), "uint32": ("I", 4), "uint8": ("B", 1)}[
        primitive
    ]
    path = output / relative
    filesystem_path(path).parent.mkdir(parents=True, exist_ok=True)
    with filesystem_path(path).open("xb") as raw:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as compressed:
            for start in range(0, len(values), width):
                row = [
                    value if code == 1 else 0
                    for value, code in zip(
                        values[start : start + width], validity[start : start + width]
                    )
                ]
                compressed.write(struct.pack("<" + format_code * len(row), *row))
    return dict(
        path=relative,
        sha256=digest(path),
        primitive=primitive,
        byteOrder="little-endian",
        decodedBytes=len(values) * size,
        compression="gzip",
    )


def _colour(value, maximum):
    endpoint = NUMERIC_COLOURS[0 if value < 0 else 2]
    fraction = abs(value) / maximum
    return tuple(
        int(round(a + (b - a) * fraction)) for a, b in zip(NUMERIC_COLOURS[1], endpoint)
    )


def _category_colour(label, unchanged):
    if unchanged:
        return (201, 207, 209)
    # The decoded transition, rather than dictionary order, identifies the colour.
    raw = hashlib.sha256(label.encode("utf-8")).digest()
    return tuple(48 + value * 160 // 255 for value in raw[:3])


def _hex(colour):
    return "#" + "".join(f"{channel:02x}" for channel in colour)


def _images(output, name, field, grid, receipt):
    width, height = grid["width"], grid["height"]
    values, codes, slug = field["values"], field["validity"], field["slug"]
    coverage = dict(
        plannedSamples=len(values), validSamples=sum(code == 1 for code in codes)
    )
    if field["kind"] == "numeric":
        maximum = max(
            (abs(value) for value, code in zip(values, codes) if code == 1), default=0
        )
        display_max = max(1, maximum)

        def colour_at(value):
            return _colour(value, display_max)

        legend: dict[str, Any] = dict(
            title=field.get("title", f"{name} · after − before"),
            paletteVersion=PALETTE,
            units=field["units"],
            observedMaximumAbsolute=maximum,
            symmetricRange=[-display_max, display_max],
            interpolation="Linear RGB on equal-magnitude negative and positive half-scales; zero is neutral.",
            swatches=[
                dict(label=str(value), value=value, color=_hex(colour))
                for value, colour in zip(
                    (-display_max, 0, display_max), NUMERIC_COLOURS
                )
            ],
        )
    else:
        unchanged = set(field.get("unchangedCodes", []))
        palette = [
            _category_colour(label, code in unchanged)
            for code, label in enumerate(field["dictionary"])
        ]

        def category_colour_at(value):
            return palette[value]

        colour_at = category_colour_at

        legend = dict(
            title=field.get("title", f"{name} transitions · before → after"),
            paletteVersion="comparison-decoded-transition-v1",
            units="transition-index",
            dictionary=field["dictionary"],
            unchangedCodes=sorted(unchanged),
            swatches=[
                dict(label=label, code=code, color=_hex(palette[code]))
                for code, label in enumerate(field["dictionary"])
            ],
        )
    legend["conventions"] = dict(
        alignment="One pixel per global retained sample; no resizing or interpolation.",
        missing="Transparent pixels have missing or inapplicable pairs; numeric denominators exclude them.",
        direction="after minus before; transitions before to after",
    )
    legend["data"] = f"{slug}.json"
    relative = f"images/{slug}.png"
    pixels = bytearray(len(values) * 4)
    for index, (value, code) in enumerate(zip(values, codes)):
        if code == 1:
            pixels[index * 4 : index * 4 + 4] = bytes((*colour_at(value), 255))
    _write(output / relative, rgba_png(width, height, pixels))
    layers = {slug: dict(image=relative, legend=legend, coverage=coverage)}
    _json(
        output,
        f"images/{slug}.json",
        dict(
            schemaVersion=1,
            kind="preview-comparison-map",
            id=slug,
            field=name,
            grid=grid,
            legend=legend,
            coverage=coverage,
            plane=receipt,
        ),
    )
    if field["kind"] == "categorical":
        for index, (value, code) in enumerate(zip(values, codes)):
            if code != 1 or value in unchanged:
                pixels[index * 4 : index * 4 + 4] = b"\0\0\0\0"
        overlay = f"images/{slug}-changed.png"
        _write(output / overlay, rgba_png(width, height, pixels))
        layers[slug]["changeOverlay"] = dict(
            path=overlay,
            sha256=digest(output / overlay),
            transparent="unchanged, unobserved or inapplicable; consult full transition map and validity plane",
        )
    return layers


def _transitions(output, comparison):
    tables = {}
    for name, summary in comparison.get("fields", {}).items():
        rows = summary.get("transitions") if isinstance(summary, dict) else None
        if not rows:
            continue
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,63}", name):
            raise ValueError("Unsafe transition table name")
        content = io.StringIO(newline="")
        writer = csv.writer(content)
        writer.writerow(("before", "after", "count"))
        writer.writerows((row["before"], row["after"], row["count"]) for row in rows)
        relative = f"transitions/{_slug(name)}.csv"
        _write(output / relative, content.getvalue().encode("utf-8"))
        tables[name] = dict(
            path=relative, sha256=digest(output / relative), rows=len(rows)
        )
    return tables
