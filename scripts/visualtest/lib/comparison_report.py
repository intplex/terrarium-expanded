"""Lossless offline products for a verified global-grid preview comparison."""

from __future__ import annotations

import csv
import gzip
import hashlib
from html import escape
import io
import json
from pathlib import Path
import re
import struct

from map_presentation import STYLE, map_cards
from map_viewer import (
    ASSETS,
    DATA_EDGE,
    MAX_SCRIPT_BYTES,
    _href,
    _pyramid,
    _write,
    script_json,
    viewer_markup,
)
from typing import Any


from preview_bundle import (
    MAX_REGIONAL_SAMPLES,
    SPACINGS,
    digest,
    filesystem_path,
    regional_bounds,
)
from raster_png import rgba_png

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
        if isinstance(dictionary, list) and field["kind"] == "categorical" and any(
            type(code) is not int or not 0 <= code < len(dictionary)
            for code in unchanged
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


def _viewer(output, comparison, grid, bounds, fields, layers):
    manifest: dict[str, Any] = dict(
        schemaVersion=1,
        kind="preview-map-viewer",
        id=comparison["id"],
        title="Before and after · " + comparison["classification"],
        inspectBundle=dict(path=str(Path(output).resolve())),
        blockBounds=bounds,
        grid={key: value for key, value in grid.items() if key != "blockBounds"},
        zoom=grid.get("zoom"),
        coverage=dict(
            plannedSamples=grid["width"] * grid["height"],
            validSamples=sum(
                code == 1 for code in next(iter(fields.values()))["validity"]
            ),
        ),
        layers=[],
        dataTiles=[],
        fieldLabels=[
            [
                name,
                field.get(
                    "title",
                    f"{name} {'delta (after − before)' if field['kind'] == 'numeric' else 'transition (before → after)'}",
                ),
            ]
            for name, field in fields.items()
        ],
        limits=dict(
            dataCacheEntries=8,
            imageCacheEntries=64,
            maxZoom=64,
            minZoom=1 / max(grid["width"], grid["height"]),
        ),
        conventions=dict(
            comparison="Same verified grid; numeric values are after − before. "
            + comparison["classification"],
            samples="clamped-cell-centre-v1; gaps at spacing > 1 are unsampled",
            sources="Attribution depends on the recorded input identity classification.",
        ),
    )
    for name, layer in layers.items():
        levels = _pyramid(
            output,
            name,
            output / layer["image"],
            grid["width"],
            grid["height"],
            "viewer",
        )
        manifest["layers"].append(
            dict(
                id=name,
                title=layer["legend"]["title"],
                legend=layer["legend"],
                coverage=layer["coverage"],
                image=layer["image"],
                metadata=f"images/{name}.json",
                levels=levels,
            )
        )
        last = levels[-1]
        layer["overview"] = last["template"].format(
            level=last["level"], column=0, row=0
        )
    width, height = grid["width"], grid["height"]
    for row in range(0, height, DATA_EDGE):
        for column in range(0, width, DATA_EDGE):
            cw, ch = min(DATA_EDGE, width - column), min(DATA_EDGE, height - row)
            indexes = [
                v * width + u
                for v in range(row, row + ch)
                for u in range(column, column + cw)
            ]
            chunk_id = f"data-{len(manifest['dataTiles']):06d}"
            chunk_fields = {}
            for name, field in fields.items():
                codes = [field["validity"][i] for i in indexes]
                chunk_fields[name] = dict(
                    values=[
                        field["values"][i] if code == 1 else 0
                        for i, code in zip(indexes, codes)
                    ],
                    validity=codes,
                    units=field["units"],
                )
                if field["kind"] == "categorical":
                    chunk_fields[name]["dictionary"] = field["dictionary"]
            window = [column, row, cw, ch]
            payload = dict(id=chunk_id, window=window, fields=chunk_fields)
            content = f"TerrainViewerData({script_json(chunk_id)},{script_json(payload)});\n".encode(
                "utf-8"
            )
            if len(content) > MAX_SCRIPT_BYTES:
                raise ValueError("Comparison viewer chunk exceeds its byte budget")
            relative = f"viewer/data/{chunk_id}.js"
            _write(output / relative, content)
            manifest["dataTiles"].append(
                dict(
                    id=chunk_id,
                    path=relative,
                    window=window,
                    evidence=[
                        dict(
                            label="Comparison values, source identities and changed regions",
                            href="comparison.json",
                        )
                    ],
                    sourceSummary=dict(classification=comparison["classification"]),
                )
            )
    for asset in ("map-viewer.js", "map-viewer.css"):
        _write(output / "viewer" / asset, (ASSETS / asset).read_bytes())
    return _json(output, "viewer/manifest.json", manifest)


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


def _parent_links(output, comparison):
    links = []
    for name, parent in comparison.get("parents", {}).items():
        root = parent.get("root")
        if not root:
            continue
        path = Path(root) / "preview.json"
        if filesystem_path(path).is_file():
            links.append(
                f'<a href="{escape(_href(output, path), quote=True)}">{escape(name)} parent index</a>'
            )
    return " · ".join(links)


def _source_rows(output, comparison):
    sections = []
    for field, location in comparison.get("reviewLocations", {}).items():
        links = []
        for side, records in location.get("sourceRows", {}).items():
            root = comparison.get("parents", {}).get(side, {}).get("root")
            if not root:
                continue
            for record in records[:128]:
                path = (Path(root) / record["plane"]["path"]).resolve()
                if (
                    not path.is_relative_to(Path(root).resolve())
                    or not filesystem_path(path).is_file()
                ):
                    raise ValueError(
                        "Comparison source row link escaped or is missing from its parent"
                    )
                href = escape(_href(output, path), quote=True)
                label = escape(
                    f"{side}: row {record['row']}, columns [{record['startColumn']}, {record['endColumnExclusive']})"
                )
                links.append(
                    f'<li><a href="{href}">{label}</a> · SHA-256 {escape(record["plane"]["sha256"])}</li>'
                )
        sections.append(
            f"<details><summary>{escape(field)} · {escape(location['regionId'])}</summary><ul>{''.join(links)}</ul></details>"
        )
    return "".join(sections)


def _report(
    output,
    comparison,
    grid,
    regions,
    layers,
    viewer,
    plane_reference,
    region_reference,
    transitions,
):
    def text(value):
        return escape(
            json.dumps(value, ensure_ascii=False, allow_nan=False)
            if isinstance(value, (dict, list))
            else str(value)
        )

    region_sections = []
    for field, records in regions.items():
        if not records:
            continue
        rows = []
        for region in records[:20]:
            rows.append(
                "<tr>"
                + "".join(
                    f"<td>{text(region.get(key))}</td>"
                    for key in (
                        "id",
                        "samples",
                        "blockBounds",
                        "peak",
                        "representative",
                        "rowSpans",
                    )
                )
                + "</tr>"
            )
        region_sections.append(
            f"<details><summary>{text(field)} · {len(records)} regions · largest {records[0]['samples']} samples</summary>"
            f"<div class=region-table><table><thead><tr><th>ID</th><th>Samples</th><th>Bounds</th><th>Peak</th><th>Representative</th><th>Original global numeric row spans [row, first column, end column exclusive]</th></tr></thead><tbody>{''.join(rows)}</tbody></table></div></details>"
        )
    summaries = "".join(
        f"<details><summary>{text(name)}</summary><pre>{text(value)}</pre></details>"
        for name, value in comparison.get("fields", {}).items()
    )
    tables = " · ".join(
        f'<a href="{escape(item["path"], quote=True)}">{text(name)} transition counts (CSV)</a>'
        for name, item in transitions.items()
    )
    overlays = " · ".join(
        f'<a href="{escape(layer["changeOverlay"]["path"], quote=True)}">{text(name)} changed overlay</a>'
        for name, layer in layers.items()
        if "changeOverlay" in layer
    )
    html = (
        '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
        "<title>Preview before and after</title>"
        "<style>body{font:16px system-ui,sans-serif;margin:2rem;max-width:1400px;color:#18282c;line-height:1.5;overflow-wrap:anywhere}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f3f5f5;padding:.8rem}.region-table{overflow-x:auto}.region-table table{min-width:48rem}table{border-collapse:collapse;max-width:100%}td,th{border:1px solid #ccd4d6;padding:.4rem;text-align:left;vertical-align:top}details{margin:.5rem 0}summary{cursor:pointer}h2{margin-top:2rem}"
        + STYLE
        + "</style>"
        f"<h1>Preview before and after · {text(comparison['classification'])}</h1>"
        "<p>Signed values are after − before. Category transitions run from before to after. "
        "North is up; one pixel is one retained sample. Missing pairs never enter numeric denominators. "
        "These are production terrain model observations, with no generated Minecraft blocks.</p>"
        f'<p>{_parent_links(output, comparison)} · <a href="comparison.json">Complete comparison and identity explanation</a> · '
        f'<a href="{plane_reference["path"]}">Lossless plane receipts</a> · <a href="{region_reference["path"]}">All changed regions and original global numeric row spans</a></p>'
        f"<details><summary>Attribution and input identity</summary><pre>{text(comparison.get('identity', {}))}</pre></details>"
        + viewer_markup(output, viewer)
        + "<h2>Numeric summaries and transition counts</h2>"
        + summaries
        + f"<p>{tables}</p><p>{overlays}</p>"
        + "<h2>Largest changed regions</h2><p>Four-connected retained samples join across tile seams. "
        "Region ranks and tie-breaks are recorded in comparison.json. The first 20 regions per field appear here; "
        "the complete list is retained in regions.json. Global row spans locate the unchanged parent numeric rows.</p>"
        + "".join(region_sections)
        + "<h2>Largest components in original numeric rows</h2><p>Links open the original compressed numeric planes. Row and column offsets are zero-based within each parent tile; plane receipts give types and decoded dimensions. Up to 128 spans per parent appear here; comparison.json retains all linked spans.</p>"
        + _source_rows(output, comparison)
        + "<h2>Aligned maps and exact legends</h2>"
        + map_cards(layers)
        + "</html>"
    )
    _write(output / "report.html", html.encode("utf-8"))
    return dict(path="report.html", sha256=digest(output / "report.html"))


def write_comparison_products(output, comparison, grid, planes, validity, regions=None):
    """Return product references for ``comparison.products``; caller saves its index.

    ``planes`` maps field names to sequences under ``values``, ``kind``
    (numeric/categorical), optional ``units``, categorical ``dictionary`` and
    ``unchangedCodes``. ``validity`` maps the same fields to 0/1/2 sequences.
    Numeric values are signed integer after-minus-before differences and use
    int64 on disk, preserving even the difference of extreme int32 heights.
    """
    output = Path(output)
    bounds, fields = _validated(grid, planes, validity)
    regions = regions or {}
    receipts, layers = {}, {}
    for name, field in fields.items():
        slug, codes = field["slug"], field["validity"]
        primitive = "int64" if field["kind"] == "numeric" else "uint32"
        receipt = _plane(
            output,
            f"planes/{slug}.bin.gz",
            field["values"],
            codes,
            grid["width"],
            primitive,
        )
        receipt.update(
            shape=[grid["height"], grid["width"]],
            units=field["units"],
            role="signed-delta" if field["kind"] == "numeric" else "transition",
            validity=_plane(
                output,
                f"planes/{slug}-valid.bin.gz",
                codes,
                bytearray([1]) * len(codes),
                grid["width"],
                "uint8",
            ),
        )
        if field["kind"] == "categorical":
            receipt["dictionary"] = field["dictionary"]
        receipts[name] = receipt
        layers.update(_images(output, name, field, grid, receipt))
    plane_reference = _json(
        output,
        "planes.json",
        dict(
            schemaVersion=1,
            kind="preview-comparison-planes",
            id=comparison["id"],
            grid=grid,
            fields=receipts,
        ),
    )
    region_reference = _json(
        output,
        "regions.json",
        dict(
            schemaVersion=1,
            kind="preview-comparison-regions",
            id=comparison["id"],
            fields=regions,
        ),
    )
    transitions = _transitions(output, comparison)
    viewer = _viewer(output, comparison, grid, bounds, fields, layers)
    report = _report(
        output,
        comparison,
        grid,
        regions,
        layers,
        viewer,
        plane_reference,
        region_reference,
        transitions,
    )
    return dict(
        planes=plane_reference,
        regions=region_reference,
        transitions=transitions,
        layers=layers,
        viewer=viewer,
        report=report,
    )
