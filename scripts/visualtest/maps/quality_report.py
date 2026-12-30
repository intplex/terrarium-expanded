"""Static source-coverage inspectors and exact replay record pages."""

from __future__ import annotations

import json
from html import escape

from visualtest.maps.quality_policy import CONVENTIONS


def _records_html(records: list[dict]) -> str:
    sections = []
    for record in records:
        title, anchor, document = record["role"], record["anchor"], record["document"]
        sections.append(
            f'<section id="{anchor}"><h2>{escape(title)}</h2><p>Verified original reference: <code>{escape(json.dumps(record["reference"]))}</code></p><pre>{escape(json.dumps(document, indent=2))}</pre>'
        )
        label = "observation" if record["role"] == "provenance" else "entry"
        items = (
            document.get("observations", [])
            if label == "observation"
            else document.get("inventory", {}).get("records", [])
        )
        for number, item in enumerate(items):
            sections.append(
                f'<details id="{anchor}-{label}-{number}" open><summary>{label} {number}</summary><pre>{escape(json.dumps(item, indent=2))}</pre></details>'
            )
        sections.append("</section>")
    return (
        '<!doctype html><meta charset="utf-8"><title>Verified source record values</title><style>body{font:16px system-ui;margin:2rem;max-width:1100px}pre,code{white-space:pre-wrap;overflow-wrap:anywhere}section{border-top:1px solid #aaa;margin-top:2rem}</style><h1>Verified source record values</h1><p>These are decoded records from verified parent receipts. Original paths and byte hashes identify the originals. Inventory scope includes shared snapshots, halo samples and lake lookups; no per-column input attribution is inferred.</p><a href="quality.html">Source quality map</a>'
        + "".join(sections)
    )


def _html(document: dict, *, detailed_json=True) -> str:
    legend, coverage = document["legend"], document["coverage"]

    def swatches(stops, counts):
        return "".join(
            f'<tr><td><span class="swatch" style="background:{stop["color"] or "transparent"}"></span>{escape(stop["label"])}</td><td>{counts[stop["category"]]}</td></tr>'
            for stop in stops
        )

    dataset_rows = (
        "".join(
            f'<li><a href="{escape(row["record"], quote=True)}">{escape(str(row["dataset"]))}</a> · {row["phase"]} · scope: {escape(str(row["scope"]))}</li>'
            for row in document["datasets"]
        )
        or "<li>No consumed-input identities were retained.</li>"
    )
    data = (
        json.dumps(document, allow_nan=False)
        .replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
    )
    overlay = legend["recoveryOverlay"]
    overlay_image = (
        '<img class="overlay" id="recovery" src="quality-recovery.png" alt="" hidden>'
        if overlay
        else ""
    )
    overlay_toggle = (
        '<label><input type="checkbox" id="show-recovery">Show observed replay decisions</label>'
        if overlay
        else "<p>No classified recovery replay is available. Unexamined decisions remain unclassified.</p>"
    )
    return (
        '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Source coverage and recovery evidence</title>'
        "<style>body{font:16px system-ui;margin:2rem;max-width:1100px;color:#203036;line-height:1.5}.stack{position:relative;width:min(100%,768px);line-height:0}.map{width:100%;display:block;height:auto;cursor:crosshair;image-rendering:pixelated}.overlay{position:absolute;inset:0;width:100%;height:100%;pointer-events:none;image-rendering:pixelated}.swatch{display:inline-block;width:1rem;height:1rem;vertical-align:middle;margin-right:.5rem;border:1px solid #777}td{padding:.2rem 1rem .2rem 0}pre,code{white-space:pre-wrap;overflow-wrap:anywhere}pre{background:#f2f4f3;padding:.7rem}a{color:#175974}</style>"
        "<h1>Source coverage and recovery evidence</h1><p>↑ N · X east; Z south. One PNG pixel is one retained sample. Spacing above one leaves unobserved columns between samples.</p>"
        f"<p>Original model values: {coverage['validSamples']} / {coverage['plannedSamples']} retained samples; degraded support: {coverage['degradedSamples']}. Inland water disabled: {coverage['inlandWaterDisabledSamples']}.</p>"
        '<div class="stack"><img class="map" id="map" src="quality.png" alt="Original source coverage">'
        + overlay_image
        + "</div><p>"
        + overlay_toggle
        + "</p>"
        "<p>Coverage describes the original retained model. The separate recovery overlay describes optional <code>preview-replay</code> decisions before snapshot-level refinement in the algorithm. Execution occurs later; it does not establish original generation-time recovery. A configured recovery rule alone never colours the overlay.</p>"
        f"<p>Replay observations: {coverage['replayObservationSamples']} / {coverage['plannedSamples']} samples; complete {coverage['replayCompleteSamples']}, failed {coverage['replayFailedSamples']}, classified decisions {coverage['recoveryClassifiedSamples']}.</p>"
        '<pre id="coordinate" role="status" aria-live="polite">Click a sample to inspect coordinates, support and its exact replay record.</pre><p id="record-link"></p>'
        "<h2>Original coverage · retained samples</h2><table>"
        + swatches(legend["coverageSwatches"], coverage["categorySampleCounts"])
        + "</table><h2>Replay decisions · retained samples</h2><table>"
        + swatches(legend["recoverySwatches"], coverage["recoveryCategorySampleCounts"])
        + "</table>"
        "<h2>Consumed datasets</h2><p>Inventories cover the batch, shared snapshots, halo samples and lake lookups. They do not attribute a particular dataset read to the selected column. Code and source hashes are separate; hashes alone cannot reconstruct bytes.</p><ul>"
        + dataset_rows
        + "</ul>"
        '<p><a href="quality.png">Coverage PNG</a> · <a href="quality.json">Coordinates, values and legend</a> · <a href="quality-records.html">Verified source record values</a></p>'
        f"<details><summary>Coverage and conventions</summary><pre>{escape(json.dumps({'coverage': coverage, 'conventions': CONVENTIONS}, indent=2))}</pre></details>"
        '<script type="application/json" id="data">' + data + "</script>"
        r"""<script>
const data=JSON.parse(document.getElementById('data').textContent),map=document.getElementById('map');
const toggle=document.getElementById('show-recovery');if(toggle)toggle.addEventListener('change',event=>{document.getElementById('recovery').hidden=!event.target.checked;});
map.addEventListener('click',event=>{
 const box=map.getBoundingClientRect();
 const u=Math.min(data.grid.width-1,Math.max(0,Math.floor((event.clientX-box.left)/box.width*data.grid.width)));
 const v=Math.min(data.grid.height-1,Math.max(0,Math.floor((event.clientY-box.top)/box.height*data.grid.height))),i=v*data.grid.width+u;
 const rows=[`X ${data.xCoordinates[u]}, Z ${data.zCoordinates[v]}; retained sample (${u}, ${v})`];
 for(const [field,values]of Object.entries(data.values))if(field!=='replayRecord')rows.push(`${field}: ${JSON.stringify(values[i])}`);
 document.getElementById('coordinate').textContent=rows.join('\n');
 const links=document.getElementById('record-link');links.replaceChildren();
 if(data.values.replayRecord[i]){const a=document.createElement('a');a.href=data.values.replayRecord[i];a.textContent='Exact retained replay observation';links.appendChild(a);}
});
</script></html>"""
    ).replace(
        "Coordinates, values and legend",
        "Coordinates, values and legend" if detailed_json else "Map summary and legend",
    )
