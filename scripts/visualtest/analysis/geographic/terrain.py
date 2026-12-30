"""Measure structure-masked ground discontinuities and transects."""

import hashlib
import json
from collections import Counter
from pathlib import Path

from .model import _known_ground, _profile


def _structure_mask(bundle):
    cols, bounds = bundle["columns"], bundle["bounds"]
    mask = [False] * len(cols)
    path = Path(bundle["root"]) / "data/structures.json"
    if not path.is_file():
        return mask, {
            "status": "unavailable",
            "explanation": "Structure records were not retained; no footprint exclusion could be made.",
        }
    document = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(document.get("starts"), list):
        raise ValueError("Structure records must contain a starts array")
    relevant = []
    for start in document["starts"]:
        b = start.get("bounds")
        if not isinstance(b, dict) or not all(
            isinstance(b.get(k), int) and not isinstance(b.get(k), bool)
            for k in ("minX", "minZ", "maxXInclusive", "maxZInclusive")
        ):
            raise ValueError("Structure start has missing or invalid horizontal bounds")
        x0, x1 = (
            max(bounds["minX"], b["minX"]),
            min(bounds["maxXExclusive"], b["maxXInclusive"] + 1),
        )
        z0, z1 = (
            max(bounds["minZ"], b["minZ"]),
            min(bounds["maxZExclusive"], b["maxZInclusive"] + 1),
        )
        if x0 >= x1 or z0 >= z1:
            continue
        relevant.append({"id": start.get("id"), "bounds": b})
        for z in range(z0, z1):
            for x in range(x0, x1):
                mask[(z - bounds["minZ"]) * bundle["width"] + x - bounds["minX"]] = True
    return mask, {
        "status": "measured",
        "explanation": "All retained structure-start X/Z footprints are conservatively excluded, including underground starts; this may hide some genuine terrain.",
        "startsIntersectingBounds": relevant,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }


def _runs(values):
    start = None
    for i, hit in enumerate([*values, False]):
        if hit and start is None:
            start = i
        elif not hit and start is not None:
            yield start, i - start
            start = None


def _step_analysis(bundle, mask, min_step, min_run):
    b, cols, width, depth = (
        bundle["bounds"],
        bundle["columns"],
        bundle["width"],
        bundle["depth"],
    )
    histogram, leads = Counter(), []
    zoom = (
        bundle["manifest"].get("region", {}).get("zoom", _profile(bundle).get("zoom"))
    )
    half_span = (
        128 * 2**zoom
        if isinstance(zoom, int) and not isinstance(zoom, bool) and 0 <= zoom <= 30
        else None
    )
    hits, measured = 0, 0
    for axis, lines, length in (("x", width - 1, depth), ("z", depth - 1, width)):
        for line in range(lines):
            selected, deltas = [], []
            for along in range(length):
                i = along * width + line if axis == "x" else line * width + along
                j = i + (1 if axis == "x" else width)
                eligible = (
                    not mask[i]
                    and not mask[j]
                    and _known_ground(cols[i])
                    and _known_ground(cols[j])
                )
                step = (
                    abs(cols[i]["groundY"] - cols[j]["groundY"]) if eligible else None
                )
                if step is not None:
                    measured += 1
                    histogram[step] += 1
                    hits += step >= min_step
                selected.append(step is not None and step >= min_step)
                deltas.append(step)
            for start, count in _runs(selected):
                if count < min_run:
                    continue
                boundary = b["minX" if axis == "x" else "minZ"] + line + 1
                run_start = b["minZ" if axis == "x" else "minX"] + start
                leads.append(
                    {
                        "axis": axis,
                        "boundary": boundary,
                        "runStart": run_start,
                        "runEndExclusive": run_start + count,
                        "lengthBlocks": count,
                        "maximumStep": max(deltas[start : start + count]),
                        "minimumStep": min(deltas[start : start + count]),
                        "chunkAligned": boundary % 16 == 0,
                        "terrainTileAligned": (boundary + half_span) % 256 == 0
                        if half_span is not None
                        else None,
                    }
                )
    leads.sort(
        key=lambda a: (
            -a["lengthBlocks"],
            -a["maximumStep"],
            a["axis"],
            a["boundary"],
            a["runStart"],
        )
    )
    return histogram, leads, measured, hits


def _transect(bundle, leads):
    width, depth, b = bundle["width"], bundle["depth"], bundle["bounds"]
    if leads:
        lead = leads[0]
        axis, fixed = (
            lead["axis"],
            (lead["runStart"] + lead["runEndExclusive"] - 1) // 2,
        )
    else:
        axis, fixed = "x", b["minZ"] + depth // 2
    indices = (
        [(fixed - b["minZ"]) * width + i for i in range(width)]
        if axis == "x"
        else [i * width + fixed - b["minX"] for i in range(depth)]
    )
    samples = []
    for i in indices:
        c = bundle["columns"][i]
        source = bundle["sources"][i] if bundle.get("sources") else {}
        samples.append(
            {
                "x": c["x"],
                "z": c["z"],
                "groundY": c.get("groundY") if _known_ground(c) else None,
                "waterTopY": c.get("waterTopY"),
                "iceY": c.get("iceY"),
                "terrainY": source.get("terrainY"),
                "effectiveSolidTopY": source.get("effectiveSolidTopY"),
                "biomeId": c.get("biomeId"),
                "surfaceWater": c.get("surfaceWater"),
            }
        )
    return {
        "axis": axis,
        "fixedCoordinate": fixed,
        "selection": "Perpendicular through longest measured discontinuity"
        if leads
        else "Region-centre context; no qualifying discontinuity",
        "samples": samples,
    }
