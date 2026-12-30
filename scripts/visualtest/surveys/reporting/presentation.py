"""Build bounded survey galleries, HTML views and atomic derived text."""

from __future__ import annotations

import html
import json
import uuid
from pathlib import Path

from .inputs import LAYERS, _bundle_file, _hash, _relative_url


def _gallery(tiles, limit):
    candidates = [tile for tile in tiles if tile["captures"]]
    chosen = []
    indices = sorted(
        {
            round(i * (len(candidates) - 1) / max(1, min(limit, len(candidates)) - 1))
            for i in range(min(limit, len(candidates)))
        }
    )
    for index in indices:
        for capture in candidates[index]["captures"]:
            if _hash(Path(capture["_file"])) == capture["sha256"]:
                chosen.append({k: v for k, v in capture.items() if k != "_file"})
                break
    return chosen


def _previous_attempts(directory, record):
    """Index earlier outcomes without counting their observations twice."""
    attempts = []
    for index, previous in enumerate(record.get("attempts", []), 1):
        if not isinstance(previous, dict):
            continue
        attempt = {
            "attemptNumber": previous.get("attemptNumber", index),
            "runId": previous.get("runId"),
            "state": previous.get("state", "unknown"),
            "pipelineStatus": previous.get("runStatus", "not_recorded"),
            "launcherStatus": previous.get("launcherStatus", "not_recorded"),
            "explanations": [
                str(stage.get("explanation", ""))
                for stage in previous.get("components", {}).values()
                if isinstance(stage, dict)
                and stage.get("status") in ("failed", "incomplete", "unavailable")
            ],
        }
        spelling = previous.get("exportDirectory") or previous.get("runDirectory")
        if spelling:
            bundle = Path(spelling)
            if not bundle.is_absolute():
                bundle = directory / bundle
            bundle = bundle.resolve()
            path = _bundle_file(bundle, "report.html")
            if path:
                attempt["report"] = _relative_url(directory, path)
        receipt = previous.get("interruptionReceipt")
        if isinstance(receipt, str):
            path = _bundle_file(directory, receipt)
            if path:
                attempt["interruptionReceipt"] = _relative_url(directory, path)
        attempts.append(attempt)
    return attempts


def _atomic_text(path, text):
    temporary = path.with_name("." + path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        with temporary.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _atlas(summary):
    def esc(value):
        return html.escape(str(value), quote=True)

    bounds = summary["blockBounds"]
    width, depth = (
        bounds["maxXExclusive"] - bounds["minX"],
        bounds["maxZExclusive"] - bounds["minZ"],
    )
    shapes = []
    for tile in summary["tiles"]:
        b = tile["bounds"]
        x, z = b["minX"] - bounds["minX"], b["minZ"] - bounds["minZ"]
        w, h = b["maxXExclusive"] - b["minX"], b["maxZExclusive"] - b["minZ"]
        status = tile["status"]
        stroke = (
            "#bfe6bc"
            if status == "passed"
            else "#ff7878"
            if status in ("failed", "invalid")
            else "#e3bd62"
        )
        image = tile["layers"].get("surface", "")
        sources = esc(json.dumps(tile["layers"], separators=(",", ":")))
        shapes.append(
            f'<a href="#tile-{esc(tile["id"])}"><title>{esc(tile["id"])} · {esc(tile["explanation"])} · X[{b["minX"]},{b["maxXExclusive"]}) Z[{b["minZ"]},{b["maxZExclusive"]})</title><rect x="{x}" y="{z}" width="{w}" height="{h}" fill="url(#missing)" stroke="{stroke}" stroke-width="2" vector-effect="non-scaling-stroke"/>'
        )
        if tile["layers"]:
            shapes.append(
                f'<image x="{x}" y="{z}" width="{w}" height="{h}" href="{esc(image)}" data-layers="{sources}" preserveAspectRatio="none" style="image-rendering:pixelated;{"display:none" if not image else ""}"/>'
            )
        shapes.append(
            f'<rect x="{x}" y="{z}" width="{w}" height="{h}" fill="none" stroke="{stroke}" stroke-width="2" vector-effect="non-scaling-stroke"/></a>'
        )
    stripe = max(8, width / 160)
    return f'<svg id="atlas" viewBox="0 0 {width} {depth}" data-width="{width}" data-depth="{depth}" role="img" aria-label="North-up survey atlas; hatching indicates missing or unplanned evidence"><defs><pattern id="missing" patternUnits="userSpaceOnUse" width="{stripe:.3f}" height="{stripe:.3f}"><rect width="100%" height="100%" fill="#333a3e"/><path d="M0 0L{stripe:.3f} {stripe:.3f}" stroke="#687076" stroke-width="1"/></pattern></defs><rect width="{width}" height="{depth}" fill="url(#missing)"/>{"".join(shapes)}</svg>'


def _render(summary):
    def esc(value):
        return html.escape(str(value), quote=True)

    coverage = summary["coverage"]
    maps = summary.get("evidenceMode") == "maps"
    coverage_count = (
        coverage["renderedColumns"] if maps else coverage["measuredColumns"]
    )
    coverage_fraction = coverage_count / coverage["requestedColumns"]
    coverage_label = "Rendered map" if maps else "Measured"
    count_label = "rendered map columns" if maps else "measured columns"
    options = "".join(
        f'<option value="{key}">{esc(label)}</option>'
        for key, (label, _) in LAYERS.items()
        if not maps or key == "surface"
    )
    atlas = (
        f'<p><label>Layer <select id="layer">{options}</select></label><button id="zoom-in">Zoom in</button><button id="zoom-out">Zoom out</button><button id="reset">Reset</button></p><p>Drag to pan. Click a tile to read its component outcomes. Missing layers remain hatched.</p>'
        + _atlas(summary)
    )
    if maps and not coverage_count:
        atlas = (
            '<section class="empty-map" role="status"><h2>No verified terrain map is available</h2>'
            "<p>No verified surface tiles are available. Inspect the tile outcomes and attempt logs below. "
            "The collapsed footprint marks the planned area with no observed terrain.</p></section>"
            '<details id="planned-footprint"><summary>Planned footprint — no rendered terrain</summary>'
            + atlas
            + "</details>"
        )
    overview = ""
    if maps:
        image = summary["overview"]
        resolution = (
            f"{image['width']} × {image['height']} pixels at {image['blocksPerPixel']} blocks per pixel. "
            "Native tile maps use one pixel per block column."
        )
        overview = (
            "<details><summary>Empty overview file</summary><p>"
            f'<a href="surface-overview.png">Download empty coverage PNG</a> · {resolution} '
            "Every pixel is transparent because no verified surface tiles are available.</p></details>"
            if not image["sourceTiles"]
            else f'<p><a href="surface-overview.png">Open regional overhead PNG ({image["width"]} × {image["height"]})</a> · {resolution} '
            "Transparent gaps are unobserved. Original native tile images remain linked below. "
            "No client screenshots or detailed column diagnostics were requested.</p>"
        )
    details = []
    for tile in summary["tiles"]:
        links = " · ".join(
            f'<a href="{esc(tile[key])}">{label}</a>'
            for key, label in (
                ("report", "Compact map report" if maps else "Original report"),
                ("finding", "Terrain finding"),
                ("columns", "Columns"),
                ("manifest", "Manifest"),
                ("results", "Results"),
                ("attemptLog", "Attempt log"),
            )
            if tile.get(key)
        )
        links += (
            " · "
            + " · ".join(
                f'<a href="{esc(path)}">Original {esc(name)} map</a>'
                for name, path in tile["originalLayers"].items()
            )
            if tile["originalLayers"]
            else ""
        )
        rows = "".join(
            f"<tr><td>{esc(row.get('label', row.get('id', 'component')))}</td><td>{esc(row.get('status', 'unknown'))}</td><td>{esc(row.get('explanation', ''))}</td></tr>"
            for row in tile["components"]
        )
        previous = ""
        if tile["previousAttempts"]:
            items = []
            for attempt in tile["previousAttempts"]:
                link = (
                    f'<a href="{esc(attempt["report"])}">Original attempt report</a>'
                    if attempt.get("report")
                    else "Original report unavailable"
                )
                if attempt.get("interruptionReceipt"):
                    link += f' · <a href="{esc(attempt["interruptionReceipt"])}">Interruption evidence</a>'
                items.append(
                    f"<li>Attempt {esc(attempt['attemptNumber'])} · {esc(attempt['runId'])} · survey {esc(attempt['state'])} · pipeline {esc(attempt['pipelineStatus'])} · launcher {esc(attempt['launcherStatus'])}. {esc('; '.join(attempt['explanations']))} {link}</li>"
                )
            previous = f"<details><summary>Previous attempts ({len(items)})</summary><ul>{''.join(items)}</ul></details>"
        details.append(
            f'<details id="tile-{esc(tile["id"])}"><summary>{esc(tile["id"])} — {esc(tile["status"])} · {tile.get("renderedColumns", 0) if maps else tile["metrics"]["measuredColumns"] if tile["metrics"] else 0:,} {count_label}</summary><p>{esc(tile["explanation"])}</p><p>{esc(tile["bounds"])}</p><p>{links}</p><table><tr><th>Component</th><th>Outcome</th><th>Explanation</th></tr>{rows}</table>{previous}</details>'
        )
    gallery = "".join(
        f'<figure><a href="{esc(capture["path"])}"><img loading="lazy" src="{esc(capture["path"])}" alt="Assessed useful Minecraft view from tile {esc(capture["tileId"])}"></a><figcaption>{esc(capture["tileId"])} · {esc(capture["id"])} · producer {esc(capture["pipelineStatus"])}</figcaption></figure>'
        for capture in summary["gallery"]
    )
    return (
        '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>Terrain survey: {esc(summary['surveyId'])}</title><style>body{{font:16px system-ui;max-width:1400px;margin:24px auto;padding:0 20px;background:#16201d;color:#edf1ed}}a{{color:#98d5f6}}table{{border-collapse:collapse;width:100%}}td,th{{padding:8px;border:1px solid #64716c;text-align:left;vertical-align:top}}svg{{display:block;width:100%;height:65vh;background:#333a3e}}img{{max-width:100%;height:auto}}details{{margin:12px 0;padding:8px;border:1px solid #64716c}}summary{{cursor:pointer}}.empty-map{{padding:12px 20px;border:2px solid #e3bd62;background:#302c20}}.gallery{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,420px),1fr));gap:16px}}figure{{margin:0}}code,pre{{white-space:pre-wrap;overflow-wrap:anywhere}}button,select{{font:inherit;margin:4px;padding:6px}}</style>"
        f"<h1>Terrain survey: {esc(summary['surveyId'])}</h1><p><strong>{coverage_label} coverage: {coverage_count:,} / {coverage['requestedColumns']:,} projected columns ({coverage_fraction:.2%}).</strong> {summary['tileCounts']['passed']:,} passed tiles; {summary['tileCounts']['failed']:,} failed; {summary['tileCounts']['incomplete']:,} incomplete; {summary['tileCounts']['missing']:,} missing; {summary['tileCounts']['invalid']:,} invalid.</p>"
        f"<p>Prior failed attempts: {summary['priorFailedAttempts']:,}. Earlier reports remain linked below; retries do not add duplicate coverage.</p>"
        f"<p>Planned footprint: {coverage['plannedScoredColumns']:,} projected columns ({coverage['plannedFraction']:.2%}) in {summary['plannedTileCount']:,} nonoverlapping scenes. Mode: {esc(summary['mode'])}; evidence: {esc(summary.get('evidenceMode', 'diagnostics'))}. Pipeline-passed {'rendered' if maps else 'measured'} coverage: {coverage.get('pipelinePassedRenderedColumns', 0) if maps else coverage['pipelinePassedColumns']:,} columns. These fractions measure projected columns, not square kilometres. Gaps remain unsurveyed; hatching never means ocean.</p>"
        "<p>Each tile is a separate fresh world at the recorded seed/settings. This is an atlas of observations, not a seamless saved world. Halos and duplicate outside-footprint observations are excluded from totals. A passing pipeline does not establish geographic correctness.</p>"
        f"<p>Runtime/profile comparability: <strong>{esc(summary['comparability']['status'])}</strong>. {esc(summary['comparability']['explanation'])}</p>"
        f"<p><strong>North ↑ · East →</strong> · Earth zoom {summary['zoom']} · X [{summary['blockBounds']['minX']}, {summary['blockBounds']['maxXExclusive']}) · Z [{summary['blockBounds']['minZ']}, {summary['blockBounds']['maxZExclusive']}). One native map pixel represents one block column.</p>"
        + atlas
        + (
            overview
            if maps
            else '<h2>Representative useful Minecraft views</h2><p>Only assessed usable images with verified hashes are selected; full original reports retain other evidence.</p><div class="gallery">'
            + (
                gallery
                or "<p>No verified usable client screenshots are available yet.</p>"
            )
            + "</div>"
        )
        + "<h2>Tile outcomes</h2>"
        + "".join(details)
        + '<p><a href="plan.json">Immutable survey plan</a> · <a href="survey-report.json">Lossless report summary</a>'
        + (
            ' · <a href="progress.json">Execution progress and attempts</a>'
            if summary["progressSha256"]
            else ""
        )
        + "</p><details><summary>Aggregate measurements and provenance</summary><pre>"
        + esc(
            json.dumps(
                {k: v for k, v in summary.items() if k not in ("tiles", "gallery")},
                indent=2,
            )
        )
        + "</pre></details>"
        + INTERACTION
        + "</html>"
    )


INTERACTION = """<script>
(() => {
    const atlas = document.getElementById('atlas');
    const width = +atlas.dataset.width, depth = +atlas.dataset.depth;
    let bounds = [0, 0, width, depth], drag = null, moved = false;
    function draw() { atlas.setAttribute('viewBox', bounds.join(' ')); }
    function zoom(factor) {
        if (bounds[2] * factor < 1 || bounds[2] * factor > width * 8) return;
        bounds = [bounds[0] + bounds[2] * (1 - factor) / 2,
                  bounds[1] + bounds[3] * (1 - factor) / 2,
                  bounds[2] * factor, bounds[3] * factor];
        draw();
    }
    document.getElementById('zoom-in').onclick = () => zoom(.5);
    document.getElementById('zoom-out').onclick = () => zoom(2);
    document.getElementById('reset').onclick = () => {
        bounds = [0, 0, width, depth]; draw();
    };
    document.getElementById('layer').onchange = event => {
        atlas.querySelectorAll('image[data-layers]').forEach(image => {
            const source = JSON.parse(image.dataset.layers)[event.target.value];
            if (source) {
                image.setAttribute('href', source); image.style.display = '';
            } else {
                image.removeAttribute('href'); image.style.display = 'none';
            }
        });
    };
    atlas.addEventListener('pointerdown', event => {
        const matrix = atlas.getScreenCTM();
        if (!matrix) return;
        drag = {x: event.clientX, y: event.clientY, inverse: matrix.inverse(),
                start: bounds.slice()};
        moved = false;
    });
    atlas.addEventListener('pointermove', event => {
        if (!drag) return;
        const dx = event.clientX - drag.x, dy = event.clientY - drag.y;
        moved ||= Math.abs(dx) + Math.abs(dy) > 4;
        bounds[0] = drag.start[0] - drag.inverse.a * dx - drag.inverse.c * dy;
        bounds[1] = drag.start[1] - drag.inverse.b * dx - drag.inverse.d * dy;
        draw();
    });
    window.addEventListener('pointerup', () => { drag = null; });
    document.querySelectorAll('a[href^="#tile-"]').forEach(link => {
        link.addEventListener('click', event => {
            if (moved) { event.preventDefault(); moved = false; return; }
            const section = document.querySelector(link.getAttribute('href'));
            if (section) section.open = true;
        });
    });
})();
</script>"""
