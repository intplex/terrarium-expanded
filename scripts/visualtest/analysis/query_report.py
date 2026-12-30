"""Retain offline findings, Markdown reports and coordinate diagrams."""

from __future__ import annotations

import json
from html import escape
from pathlib import Path

from visualtest.analysis.query_encoding import encoded
from visualtest.previews.bundle import filesystem_path


def _retain(output, finding, root):
    output, root = Path(output).resolve(), Path(root).resolve()
    roots = [root]
    for parent in finding["inputHashes"].get("parents", {}).values():
        if isinstance(parent, dict) and isinstance(parent.get("root"), str):
            roots.append(Path(parent["root"]).resolve())
    if any(
        output == parent
        or output.is_relative_to(parent)
        or parent.is_relative_to(output)
        for parent in roots
    ):
        raise ValueError("Inspection output must be separate from its parent bundles")
    filesystem_path(output).mkdir(parents=True, exist_ok=False)
    filesystem_path(output / "coordinates.svg").write_text(
        _image(finding), encoding="utf-8"
    )
    finding["artifacts"] = {
        "finding": str(output / "finding.json"),
        "report": str(output / "finding.md"),
        "image": str(output / "coordinates.svg"),
    }
    filesystem_path(output / "query.json").write_bytes(
        encoded(finding["query"]) + b"\n"
    )
    filesystem_path(output / "finding.json").write_bytes(encoded(finding) + b"\n")
    lines = [
        f"# Offline {finding['kind']} observation",
        "",
        f"Status: {finding['status']}.",
        "",
        f"Parent: `{finding['parent']['id']}`; SHA-256 `{finding['parent']['indexSha256']}`.",
        "",
        f"Returned {len(finding['records'])} records at {finding.get('blocksPerPixel', 'unknown')} blocks per retained sample.",
        "",
        "[Coordinate-linked image](coordinates.svg) · [Exact query](query.json) · [Finding](finding.json)",
        "",
        "Cells describe retained samples. Unobserved cells are gaps; mapped terrain is not placed-block evidence.",
        "",
        "| Sample X | Sample Z | Status | Observation |",
        "| --- | --- | --- | --- |",
    ]
    for record in finding["records"]:
        point = record.get("sampled") or {}
        observation = record.get("fields", record.get("observations", {}))
        rendered = (
            json.dumps(observation, ensure_ascii=True)
            .replace("|", "&#124;")
            .replace("`", "&#96;")
        )
        lines.append(
            f"| {point.get('x', '?')} | {point.get('z', '?')} | {record.get('status', 'observed')} | {rendered} |"
        )
    lines.extend(
        [
            "",
            "Parent outcomes:",
            "",
            "```json",
            json.dumps(finding["parentOutcomes"], indent=2),
            "```",
            "",
            "Declared checks:",
            "",
            "```json",
            json.dumps(finding["expectationEvaluation"], indent=2),
            "```",
            "",
        ]
    )
    filesystem_path(output / "finding.md").write_text(
        "\n".join(lines), encoding="utf-8"
    )


def _image(finding):
    bounds = finding.get("clippedBlockBounds") or finding.get("grid", {}).get(
        "blockBounds"
    )
    if finding["kind"] == "point" and finding["records"]:
        bounds = finding["records"][0].get("cell", {}).get("blockBounds", bounds)
    svg = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1100 700">',
        '<rect width="1100" height="700" fill="#172029"/>',
        '<g font-family="monospace" font-size="15" fill="white">',
        f'<text x="20" y="25">{escape(finding["kind"])}; north up; retained cells only</text>',
    ]
    if bounds:
        w, h = (
            bounds["maxXExclusive"] - bounds["minX"],
            bounds["maxZExclusive"] - bounds["minZ"],
        )
        scale = min(1000 / w, 580 / h)
        svg.append(
            f'<text x="20" y="50">X [{bounds["minX"]},{bounds["maxXExclusive"]}); Z [{bounds["minZ"]},{bounds["maxZExclusive"]})</text>'
        )
        for record in finding["records"]:
            cell = record.get("blockBounds") or record.get("cell", {}).get(
                "blockBounds"
            )
            if cell is None:
                continue
            x = 30 + (cell["minX"] - bounds["minX"]) * scale
            z = 80 + (cell["minZ"] - bounds["minZ"]) * scale
            rw = max(1, (cell["maxXExclusive"] - cell["minX"]) * scale)
            rh = max(1, (cell["maxZExclusive"] - cell["minZ"]) * scale)
            colour = (
                "#73baac"
                if record.get("status", "observed") == "observed"
                else "#c27b7b"
            )
            title = escape(
                json.dumps(
                    {
                        "sampled": record.get("sampled"),
                        "cell": record.get("cell"),
                        "fields": record.get("fields"),
                        "score": record.get("score"),
                    }
                ),
                quote=True,
            )
            svg.append(
                f'<a href="finding.json"><rect x="{x:.3f}" y="{z:.3f}" width="{rw:.3f}" height="{rh:.3f}" fill="{colour}" stroke="#172029"><title>{title}</title></rect></a>'
            )
    svg.append("</g></svg>")
    return "".join(svg)
