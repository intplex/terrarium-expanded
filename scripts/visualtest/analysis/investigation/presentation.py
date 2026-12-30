"""Render and exclusively publish retained investigation findings."""

import html
import json
from datetime import datetime, timezone


def overlay_svg(bundle, starts, selected):
    """Render a north-up overlay without changing the underlying squaremap."""
    width, depth, bounds = bundle["width"], bundle["depth"], bundle["bounds"]
    shapes = []
    for start in starts:
        box = start["bounds"]
        x = start["startChunkX"] * 16 - bounds["minX"]
        z = start["startChunkZ"] * 16 - bounds["minZ"]
        box_x = box["minX"] - bounds["minX"]
        box_z = box["minZ"] - bounds["minZ"]
        box_width = box["maxXInclusive"] - box["minX"] + 1
        box_depth = box["maxZInclusive"] - box["minZ"] + 1
        label = html.escape(
            "minecraft:monument start chunk "
            f"({start['startChunkX']},{start['startChunkZ']})"
        )
        shapes.append(
            f'<g><title>{label}</title><rect x="{box_x}" y="{box_z}" '
            f'width="{box_width}" height="{box_depth}" fill="none" stroke="#ffea00"/>'
            f'<circle cx="{x}" cy="{z}" r="3" fill="#ffea00"/></g>'
        )
    if selected:
        selected_x = selected["x"] - bounds["minX"]
        selected_z = selected["z"] - bounds["minZ"]
        shapes.append(
            f'<circle cx="{selected_x}" cy="{selected_z}" r="5" fill="none" '
            'stroke="#ff00ff" stroke-width="2"/>'
        )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {depth}" '
        f'width="768" height="{768 * depth / width}">'
        "<title>North-up measured starts and selected coordinate; "
        "one viewBox unit per block</title>"
        f'<image href="../images/surface.png" width="{width}" height="{depth}"/>'
        f'<rect x=".5" y=".5" width="{width - 1}" height="{depth - 1}" '
        f'fill="none" stroke="white"/>{"".join(shapes)}</svg>'
    )


def measured_summary(case, evidence):
    if case == "monuments":
        count = evidence["uniqueMonumentStartsInsideScoredBounds"]
        eligible = evidence["sampledEligibleOceanColumns"]
        area = evidence["scoredAreaColumns"]
        limit = (
            "Fewer than two scored starts cannot supply a scored spacing distribution."
            if count < 2
            else "Scored spacing is descriptive and remains censored near survey edges."
        )
        return (
            f"Counted {count} unique actual monument start(s) inside "
            f"{area:,} scored block columns; {eligible:,} columns carry the sampled "
            f"monument-eligible biome tag ({eligible / area:.2%} of area). "
            f"{limit} Sampled tag coverage is not the full vanilla eligibility "
            "predicate; excess density and historical reproduction remain unverified."
        )
    if case == "coast":
        leads = evidence["largestMeasuredTransitions"]
        if leads:
            lead = leads[0]
            a, b = lead["a"], lead["b"]
            measured = (
                "Largest measured known-ground transition is "
                f"{lead['groundStep']} block(s), "
                f"({a['x']},{lead['aGroundY']},{a['z']}) to "
                f"({b['x']},{lead['bGroundY']},{b['z']}); "
                f"chunk boundary={str(lead['chunkBoundary']).lower()}, "
                f"selected-water edge={str(lead['selectedWaterEdge']).lower()}."
            )
        else:
            measured = (
                "No known-ground transitions or selected-water edges were measured in"
                " these bounds."
            )
        source = (
            "Separate production source references give a generated-ground minus "
            f"source-solid-top range of {evidence['groundMinusSourceSolidTopRange']}."
            if evidence["sourceSamplingPresent"]
            else "Separate production source references are unavailable in this run."
        )
        return (
            f"{measured} {source} These are observation leads; applied recovery, "
            "genuine relief and defect attribution remain unverified."
        )
    return (
        f"Observed {evidence['waterComponentCount']} water-bearing-cell "
        "adjacency component(s), "
        f"including {evidence['undergroundWaterComponentCount']} with "
        f"{evidence['undergroundWaterIntervalCount']} buried-water interval(s). "
        f"{evidence['diagnosticEdgeComponentCount']} component(s) touch diagnostic "
        "edges and remain unresolved beyond those bounds. "
        "Cell adjacency does not prove a hydraulic path or a sealed cave; "
        "flooding correctness and historical reproduction remain unverified."
    )


def _finding_markdown(finding):
    """Keep finding presentation separate from exclusive evidence publication."""
    stem = finding["findingId"]
    rows = "\n".join(
        f"| {row['label']} | {row['status']} | {row['explanation'].replace('|', '/')} |"
        for row in finding["components"]
    )
    return (
        f"# Terrain investigation: {finding['case']}\n\n"
        f"Run `{finding['runId']}`, scenario `{finding['scenarioId']}`.\n\n"
        f"Status: **{finding['status']}** ({finding['reasonCode']}); "
        "Checks apply to this run; historical issue reproduction remains separate.\n\n"
        f"{finding['observedSymptom']}\n\n"
        f"[Readable report]({stem}.html), [measured map overlay]({stem}.svg), "
        f"[numeric evidence and next capture request]({stem}.json), "
        "[parent report](../report.html).\n\n"
        + "| Component | Outcome | Explanation |\n| --- | --- | --- |\n"
        + rows
        + "\n\n<details><summary>Historical reproduction and attribution limits</summary>\n\n"
        + "\n".join(f"- {gap}" for gap in finding["limitations"])
        + "\n\n</details>"
        + "\n"
    )


def _finding_html(finding):
    """Small offline report: explanation first; full evidence is expandable."""

    def esc(value):
        return html.escape(str(value), quote=True)

    stem = finding["findingId"]
    overview_ids = {"results", "launch-status", "measurements", "expectations"}
    detail_statuses = {
        "passed",
        "success",
        "complete",
        "measured",
        "checked",
        "linked",
        "not_requested",
        "not-requested",
        "not_enabled",
        "not-enabled",
        "not_linked",
        "not-linked",
    }
    overview, details = [], []
    for row in finding["components"]:
        target = (
            details
            if row["id"] not in overview_ids and row["status"] in detail_statuses
            else overview
        )
        target.append(row)

    def component_table(components):
        rows = "".join(
            f"<tr><th>{esc(row['label'])}</th><td>{esc(row['status'].replace('_', ' '))}</td>"
            f"<td>{esc(row['explanation'])}</td></tr>"
            for row in components
        )
        return (
            "<table><thead><tr><th>Component</th><th>Outcome</th><th>Explanation</th></tr></thead>"
            f"<tbody>{rows}</tbody></table>"
        )

    component_details = (
        '<details id="component-details"><summary>Completed stages and optional diagnostics</summary>'
        + component_table(details)
        + "</details>"
        if details
        else ""
    )
    figure = (
        f'<figure><img src="{esc(stem)}.geography.svg" alt="Aligned terrain diagnostics and transect">'
        "<figcaption>Measurements share world coordinates. Thresholds identify inspection leads.</figcaption></figure>"
        if finding.get("geography")
        else ""
    )
    capture = finding.get("supportingCapture")
    if capture:
        assessment = capture.get("usefulness")
        needs_review = assessment and assessment.get("status") != "usable"
        figure += (
            "<details><summary>Linked screenshot needs visibility review</summary>"
            if needs_review
            else ""
        )
        figure += (
            f'<figure><img src="../{esc(capture["imagePath"])}" alt="Verified target screenshot">'
            "<figcaption>Verified coordinate-linked screenshot. Inspect actual visibility.</figcaption></figure>"
        )
        if needs_review:
            figure += "</details>"
    return (
        '<!doctype html><html lang="en"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>Terrain investigation: {esc(finding['case'])}</title>"
        "<style>body{font:16px system-ui;max-width:1200px;margin:24px auto;padding:0 20px;color:#202720}"
        "table{border-collapse:collapse;width:100%}th,td{border:1px solid #c9d1c9;padding:9px;text-align:left;vertical-align:top}"
        "th{min-width:140px}img{max-width:100%;height:auto}figure{margin:20px 0}"
        "pre{white-space:pre-wrap;overflow-wrap:anywhere}summary{cursor:pointer}code{overflow-wrap:anywhere}</style>"
        f"<h1>Terrain investigation: {esc(finding['case'])}</h1>"
        f"<p>Run <code>{esc(finding['runId'])}</code> · Finding <code>{esc(stem)}</code></p>"
        f"<p><strong>Terrain checks: {esc(finding['status'])}</strong>. "
        "This outcome is separate from the world pipeline and historical reproduction.</p>"
        f"<p>{esc(finding['observedSymptom'])}</p>"
        + component_table(overview)
        + component_details
        + figure
        + f'<p><a href="{esc(stem)}.json">Lossless finding and metrics</a> · '
        f'<a href="{esc(stem)}.svg">Measured target overlay</a> · <a href="../report.html">Parent run</a></p>'
        "<details><summary>Detailed measurements, inputs and limitations</summary><pre>"
        + esc(json.dumps(finding, indent=2, allow_nan=False))
        + "</pre></details></html>\n"
    )


def publish(bundle, finding, svg, geography_svg=None):
    """Append new finding files exclusively without changing parent evidence."""
    directory = bundle["root"] / "reviews"
    directory.mkdir(exist_ok=True)
    if directory.is_symlink() or not directory.resolve().is_relative_to(bundle["root"]):
        raise ValueError("Review output escaped the owning run")
    stem = finding["findingId"]
    files = {
        f"{stem}.json": json.dumps(finding, indent=2, allow_nan=False) + "\n",
        f"{stem}.svg": svg,
        f"{stem}.md": _finding_markdown(finding),
        f"{stem}.html": _finding_html(finding),
    }
    if geography_svg is not None:
        files[f"{stem}.geography.svg"] = geography_svg
    if finding["nextRequestedView"]:
        files[f"{stem}.request.json"] = (
            json.dumps(finding["nextRequestedView"], indent=2) + "\n"
        )
    # Exclusive creation prevents two investigations from replacing earlier evidence.
    claimed = directory / f".{stem}.lock"
    with claimed.open("x", encoding="utf-8") as lock:
        lock.write(datetime.now(timezone.utc).isoformat())
    try:
        if any((directory / name).exists() for name in files):
            raise FileExistsError(
                f"Finding {stem} already exists; choose a new finding-id"
            )
        for name, content in files.items():
            temporary = directory / f".{name}.tmp"
            with temporary.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(content)
            temporary.replace(directory / name)
    finally:
        claimed.unlink()
