"""Offline comparison viewer assets, source links and report presentation."""

from __future__ import annotations

import json
from html import escape
from pathlib import Path
from typing import Any

from visualtest.maps.comparison_maps import _json
from visualtest.maps.map_presentation import STYLE, map_cards
from visualtest.maps.map_viewer import (
    ASSETS,
    DATA_EDGE,
    MAX_SCRIPT_BYTES,
    _href,
    _pyramid,
    _write,
    script_json,
    viewer_markup,
)
from visualtest.previews.bundle import digest, filesystem_path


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
