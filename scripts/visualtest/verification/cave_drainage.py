"""Bounded offline geometric cave paths; neither flow nor generation attribution."""

from __future__ import annotations

import json
from html import escape
from pathlib import Path

from visualtest.previews.bundle import digest, filesystem_path
from visualtest.verification.caves.policy import COLORS, POLICY_VERSION
from visualtest.verification.caves.search import analyze_volume


def _cross_section(volume, paths, candidates):
    if paths:
        bed, steps = paths[0]["bed"], paths[0]["steps"]
    elif candidates:
        first = candidates[0]
        bed = {
            "x": first["x"],
            "y": first["values"]["effectiveSolidTopY"],
            "z": first["z"],
        }
        steps = []
    else:
        return b'<svg xmlns="http://www.w3.org/2000/svg" width="640" height="80"><rect width="100%" height="100%" fill="white"/><text x="12" y="30" font-family="sans-serif">No mapped bed candidate; no representative opening section.</text><text x="12" y="55" font-family="sans-serif">No observed route is drawn. See result.json for completeness and bounds.</text></svg>'
    axis = "x"
    if steps and max(s["z"] for s in steps) - min(s["z"] for s in steps) > max(
        s["x"] for s in steps
    ) - min(s["x"] for s in steps):
        axis = "z"
    fixed = "z" if axis == "x" else "x"
    b = volume.metadata["observedBounds"]
    lower = max(b["min" + axis.upper()], bed[axis] - 16)
    upper = min(b["max" + axis.upper() + "Exclusive"], bed[axis] + 17)
    bottom = max(volume.metadata["minY"], bed["y"] - 32)
    top = min(volume.metadata["maxYExclusive"], bed["y"] + 17)
    if bottom >= top:
        return None
    scale = 12
    width, height = (upper - lower) * scale + 100, (top - bottom) * scale + 140
    output = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="white"/>',
        f'<text x="12" y="20" font-family="sans-serif" font-size="13">Observed {axis.upper()}/Y section at {fixed.upper()}={bed[fixed]}; tick {volume.metadata["tick"]}</text>',
        '<text x="12" y="38" font-family="sans-serif" font-size="11">Red: retained route; yellow: mapped bed. Geometry only; clipped to shown coordinates.</text>',
    ]
    selected = {(s[axis], s["y"]) for s in steps if s[fixed] == bed[fixed]}
    for y in range(bottom, top):
        for along in range(lower, upper):
            x, z = (along, bed["z"]) if axis == "x" else (bed["x"], along)
            index = volume.index(x, y, z)
            cell = None if index is None else volume.cell(index)
            category = "unobserved" if cell is None else cell["category"]
            stroke = "#d21e32" if (along, y) in selected else "#ddd"
            px, py = 60 + (along - lower) * scale, 55 + (top - y - 1) * scale
            output.append(
                f'<rect x="{px}" y="{py}" width="12" height="12" fill="{COLORS[category]}" stroke="{stroke}"><title>{escape(str((x, y, z)))} {escape(category)}</title></rect>'
            )
            if along == bed[axis] and y == bed["y"]:
                output.append(
                    f'<rect x="{px}" y="{py}" width="12" height="12" fill="none" stroke="#f5d21b" stroke-width="3"/>'
                )
        if (y - bottom) % 8 == 0:
            output.append(
                f'<text x="14" y="{64 + (top - y - 1) * scale}" font-family="sans-serif" font-size="10">Y={y}</text>'
            )
    output.extend(
        [
            f'<text x="60" y="{height - 55}" font-family="sans-serif" font-size="11">{axis.upper()}={lower} â€¦ {upper - 1}; bed {bed["x"]},{bed["y"]},{bed["z"]}</text>',
            f'<text x="12" y="{height - 35}" font-family="sans-serif" font-size="10">Air light; water blue; solid gray; waterlogged slate; other fluid orange; uncertain purple.</text>',
            f'<text x="12" y="{height - 18}" font-family="sans-serif" font-size="10">Complete coordinates and per-step highest permitted Y are retained in paths.json.</text></svg>',
        ]
    )
    return "\n".join(output).encode("utf-8")


def write_analysis(volume, output_dir, *, voxel_reference=None, max_visits=None):
    """Write retained paths/section; the caller publishes the probe result."""
    output = Path(output_dir)
    filesystem_path(output).mkdir(parents=True, exist_ok=True)
    result, paths = analyze_volume(volume, max_visits=max_visits)
    payload = {
        "schemaVersion": 1,
        "kind": "cave-coordinate-paths",
        "id": f"caves-{volume.metadata['tick']}-{volume.metadata['blockBounds']['minX']}-{volume.metadata['blockBounds']['minZ']}",
        "policyVersion": POLICY_VERSION,
        "tick": volume.metadata["tick"],
        "gameTime": volume.metadata["gameTime"],
        "blockBounds": volume.metadata["blockBounds"],
        "paths": paths,
        "pathReplay": result["pathReplay"],
    }
    if voxel_reference is not None:
        payload["volume"] = voxel_reference
    path = output / "paths.json"
    with filesystem_path(path).open("xb") as stream:
        stream.write(
            (json.dumps(payload, indent=2, allow_nan=False) + "\n").encode("utf-8")
        )
    evidence = [{"path": "paths.json", "sha256": digest(path)}]
    section = _cross_section(volume, paths, result["columns"])
    if section is not None:
        target = output / "cross-section.svg"
        with filesystem_path(target).open("xb") as stream:
            stream.write(section)
        evidence.append({"path": "cross-section.svg", "sha256": digest(target)})
    result["evidence"] = evidence
    return result
