"""Actual structure-start census and north-up observation maps."""

from __future__ import annotations

import json
import math
import shutil
from collections import defaultdict
from copy import deepcopy
from html import escape

from visualtest.maps.raster_png import rgba_png, write_new
from visualtest.previews.bundle import (
    REGISTRY_ID,
    block_bounds,
    digest,
    filesystem_path,
    integer,
    read_json,
    verify_reference,
)
from visualtest.runtime.publication import atomic_json

POLICY_VERSION = "structures-v1"
PHASE = "server-post-tick-after-full-v1"
MAX_RECORDS = 65536
MAX_BYTES = 32 * 1024 * 1024
COLORS = {
    "background": (241, 243, 237, 255),
    "scoredBox": (123, 164, 197, 255),
    "crossingBox": (225, 118, 30, 255),
    "scoredOrigin": (27, 54, 134, 255),
}


def inside(bounds, x, z):
    return (
        bounds["minX"] <= x < bounds["maxXExclusive"]
        and bounds["minZ"] <= z < bounds["maxZExclusive"]
    )


def _key(start):
    name = start.get("id")
    if not isinstance(name, str) or len(name) > 256 or not REGISTRY_ID.fullmatch(name):
        raise ValueError("Structure start requires a registry ID")
    return (
        name,
        integer(
            start.get("startChunkX"), "structure chunk X", -(1 << 27), (1 << 27) - 1
        ),
        integer(
            start.get("startChunkZ"), "structure chunk Z", -(1 << 27), (1 << 27) - 1
        ),
    )


def unique_starts(starts):
    """Deduplicate one world's starts by ID and origin; never hide conflicts."""
    if not isinstance(starts, list) or len(starts) > MAX_RECORDS:
        raise ValueError("Structure starts exceed the bounded record budget")
    unique = {}
    for start in starts:
        if not isinstance(start, dict):
            raise ValueError("Structure starts must be objects")
        key = _key(start)
        if key in unique and unique[key] != start:
            raise ValueError("Conflicting duplicate structure start")
        unique[key] = start
    return [unique[key] for key in sorted(unique)]


def _tree(points, axis=0):
    if not points:
        return None
    points.sort(key=lambda p: (p[axis], p[1 - axis]))
    middle = len(points) // 2
    return (
        points[middle],
        axis,
        _tree(points[:middle], 1 - axis),
        _tree(points[middle + 1 :], 1 - axis),
    )


def _nearest(tree, target, best=None):
    if tree is None:
        return best
    point, axis, left, right = tree
    if point != target:
        candidate = ((point[0] - target[0]) ** 2 + (point[1] - target[1]) ** 2, *point)
        if best is None or candidate < best:
            best = candidate
    delta = target[axis] - point[axis]
    near, far = (left, right) if delta < 0 else (right, left)
    best = _nearest(near, target, best)
    if best is None or delta * delta <= best[0]:
        best = _nearest(far, target, best)
    return best


def _edge(bounds, x, z):
    return min(
        x - bounds["minX"],
        bounds["maxXExclusive"] - 1 - x,
        z - bounds["minZ"],
        bounds["maxZExclusive"] - 1 - z,
    )


def nearest_neighbors(starts, bounds, observed_bounds=None):
    """Same-ID distances; include halo candidates and conservative edge censoring."""
    starts = unique_starts(starts)
    groups = defaultdict(list)
    for start in starts:
        name, x, z = _key(start)
        groups[name].append((x, z))
    trees = {name: _tree(points[:]) for name, points in groups.items()}
    rows = []
    for start in starts:
        name, cx, cz = _key(start)
        x, z = cx * 16, cz * 16
        if not inside(bounds, x, z):
            continue
        choice = _nearest(trees[name], (cx, cz))
        distance, nx, nz = (
            (math.sqrt(choice[0]) * 16, choice[1], choice[2])
            if choice
            else (None, None, None)
        )
        edge = _edge(observed_bounds or bounds, x, z)
        rows.append(
            dict(
                id=name,
                startChunkX=cx,
                startChunkZ=cz,
                x=x,
                z=z,
                nearestDistanceBlocks=distance,
                neighborStartChunkX=nx,
                neighborStartChunkZ=nz,
                distanceToScoredEdgeBlocks=_edge(bounds, x, z),
                distanceToObservedEdgeBlocks=edge,
                edgeCensored=distance is None or distance > edge,
            )
        )
    return rows


def _footprint(bounds, halo):
    halo = integer(halo, "structure halo", 0, 8)
    result = {
        "minX": (bounds["minX"] // 16 - halo) * 16,
        "minZ": (bounds["minZ"] // 16 - halo) * 16,
        "maxXExclusive": ((bounds["maxXExclusive"] - 1) // 16 + 1 + halo) * 16,
        "maxZExclusive": ((bounds["maxZExclusive"] - 1) // 16 + 1 + halo) * 16,
    }
    result["chunkCount"] = ((result["maxXExclusive"] - result["minX"]) // 16) * (
        (result["maxZExclusive"] - result["minZ"]) // 16
    )
    return result


def _full_chunks(receipt, footprint):
    expected = {
        (x, z)
        for z in range(footprint["minZ"] // 16, footprint["maxZExclusive"] // 16)
        for x in range(footprint["minX"] // 16, footprint["maxXExclusive"] // 16)
    }
    record = receipt.get("footprint", {})
    chunks = record.get("chunks")
    if not isinstance(chunks, list) or len(chunks) != len(expected):
        raise ValueError("Structures require every requested FULL chunk")
    actual = set()
    for chunk in chunks:
        if not isinstance(chunk, dict):
            raise ValueError("Invalid structure FULL chunk")
        key = (
            integer(chunk.get("x"), "FULL chunk X", -(1 << 27), (1 << 27) - 1),
            integer(chunk.get("z"), "FULL chunk Z", -(1 << 27), (1 << 27) - 1),
        )
        if (
            key in actual
            or chunk.get("complete") is not True
            or chunk.get("generation_failed") is not False
        ):
            raise ValueError("Structures require unique successful FULL chunks")
        actual.add(key)
    if (
        actual != expected
        or record.get("complete") is not True
        or any(
            record.get(key) != len(expected)
            for key in ("requested_chunk_count", "completed_chunk_count")
        )
    ):
        raise ValueError(
            "Structure FULL footprint differs from selected bounds and halo"
        )


def _generation(generation, starts, requested=None):
    if not isinstance(generation, dict):
        raise ValueError("Structures require generation switches")
    for name in ("requested", "actual"):
        switches = generation.get(name)
        if (
            not isinstance(switches, dict)
            or set(switches) != {"generateStructures", "villages"}
            or any(type(value) is not bool for value in switches.values())
        ):
            raise ValueError("Structure generation switches must be explicit booleans")
    if requested is not None and generation["requested"] != requested:
        raise ValueError("Structure generation switches differ from pinned request")
    match = generation["requested"] == generation["actual"]
    policies = generation.get("structurePolicy")
    if not isinstance(policies, list) or len(policies) > MAX_RECORDS:
        raise ValueError("Structures require bounded resolved generation policy")
    seen = set()
    for policy in policies:
        if not isinstance(policy, dict):
            raise ValueError("Invalid resolved structure policy")
        name = _key(dict(id=policy.get("id"), startChunkX=0, startChunkZ=0))[0]
        if name in seen:
            raise ValueError("Duplicate resolved structure policy")
        seen.add(name)
        for side in ("requested", "actual"):
            allowed = (
                not name.split(":", 1)[1].startswith("village_")
                or generation[side]["villages"]
            )
            if (
                type(policy.get(side + "Allowed")) is not bool
                or policy[side + "Allowed"] != allowed
            ):
                raise ValueError(
                    "Resolved structure policy differs from EarthWorldgenToggles"
                )
        match = match and policy["requestedAllowed"] == policy["actualAllowed"]
    if any(start["id"] not in seen for start in starts):
        raise ValueError("Structure start omitted from resolved generation policy")
    actual = generation["actual"]
    unexpected = sum(
        not actual["generateStructures"]
        or (
            start["id"].split(":", 1)[1].startswith("village_")
            and not actual["villages"]
        )
        for start in starts
    )
    if (
        type(generation.get("settingsMatch")) is not bool
        or generation["settingsMatch"] != match
        or type(generation.get("disabled")) is not bool
        or generation["disabled"] != (not actual["generateStructures"])
        or integer(
            generation.get("unexpectedStartCount"), "unexpected starts", 0, MAX_RECORDS
        )
        != unexpected
    ):
        raise ValueError("Structure summary differs from observed switches and starts")
    return match


def _reference(root, path):
    return dict(path=path.relative_to(root).as_posix(), sha256=digest(path))


def _source(retained, reference, expected_path):
    if not isinstance(reference, dict) or reference.get("path") != expected_path:
        raise ValueError("Structures require exact retained record path")
    size = integer(reference.get("bytes"), "structure evidence bytes", 1, MAX_BYTES)
    path = verify_reference(retained, reference)
    if filesystem_path(path).stat().st_size != size:
        raise ValueError("Structure record byte length differs from capture")
    return path


def load_evidence(retained, evidence, request, receipt):
    if (
        not isinstance(evidence, dict)
        or type(evidence.get("schemaVersion")) is not int
        or evidence.get("schemaVersion") != 1
        or evidence.get("kind") != "structures-evidence"
        or evidence.get("policyVersion") != POLICY_VERSION
    ):
        raise ValueError("Unsupported structures evidence")
    bounds = block_bounds(request.get("blockBounds"))
    footprint = _footprint(bounds, request.get("haloChunks"))
    _full_chunks(receipt, footprint)
    for key in ("phase", "tick", "gameTime"):
        if evidence.get(key) != receipt.get(key):
            raise ValueError("Structure clock differs from common observation")
    if (
        evidence.get("phase") != PHASE
        or evidence.get("blockBounds") != bounds
        or evidence.get("surveyedFootprint") != footprint
    ):
        raise ValueError("Structure bounds, phase or footprint differ from request")
    for field in ("tick", "gameTime"):
        integer(evidence.get(field), "structure " + field, 0, (1 << 63) - 1)
    path = _source(retained, evidence.get("startRecords"), "data/structures.json")
    document = read_json(path, max_bytes=MAX_BYTES)
    if (
        type(document.get("schemaVersion")) is not int
        or document.get("schemaVersion") != 1
    ):
        raise ValueError("Unsupported structure-start record schema")
    for key in (
        "policyVersion",
        "blockBounds",
        "phase",
        "tick",
        "gameTime",
        "surveyedFootprint",
        "generation",
    ):
        if document.get(key) != evidence.get(key):
            raise ValueError("Structure record header differs from capture: " + key)
    starts = unique_starts(document.get("starts"))
    for start in starts:
        _, cx, cz = _key(start)
        if (
            not inside(footprint, cx * 16, cz * 16)
            or start.get("valid", True) is not True
        ):
            raise ValueError("Invalid or out-of-footprint structure start")
        box = start.get("bounds")
        if not isinstance(box, dict) or set(box) != {
            "minX",
            "minY",
            "minZ",
            "maxXInclusive",
            "maxYInclusive",
            "maxZInclusive",
        }:
            raise ValueError("Structure bounds must preserve inclusive coordinates")
        for value in box.values():
            integer(value, "structure bounding box", -(1 << 31), (1 << 31) - 1)
        if any(
            box["min" + axis] > box["max" + axis + "Inclusive"]
            for axis in ("X", "Y", "Z")
        ):
            raise ValueError("Invalid inclusive structure bounding box")
        intersects = (
            box["maxXInclusive"] >= bounds["minX"]
            and box["minX"] < bounds["maxXExclusive"]
            and box["maxZInclusive"] >= bounds["minZ"]
            and box["minZ"] < bounds["maxZExclusive"]
        )
        if (
            type(start.get("startInsideInterior")) is not bool
            or start["startInsideInterior"] != inside(bounds, cx * 16, cz * 16)
            or type(start.get("intersectsInterior")) is not bool
            or start["intersectsInterior"] != intersects
        ):
            raise ValueError("Structure origin/overlap flags differ from coordinates")
    if integer(
        evidence.get("uniqueStartCount"), "unique starts", 0, MAX_RECORDS
    ) != len(starts):
        raise ValueError("Structure unique count differs from start records")
    _generation(evidence.get("generation"), starts, request.get("structures"))
    config_path = _source(
        retained,
        evidence.get("monumentConfiguration"),
        "configuration/vanilla-monument.json",
    )
    config = read_json(config_path, max_bytes=MAX_BYTES)
    if (
        config.get("snapshotTick") != evidence["tick"]
        or not isinstance(config.get("structureSet", {}).get("placement"), dict)
        or any(
            not isinstance(config.get(key), list)
            for key in (
                "resolvedMonumentBiomes",
                "resolvedOceanBiomes",
                "resourceStack",
            )
        )
    ):
        raise ValueError(
            "Structures require matching monument placement and biome tag evidence"
        )
    for field in ("resolvedMonumentBiomes", "resolvedOceanBiomes"):
        for name in config[field]:
            _key(dict(id=name, startChunkX=0, startChunkZ=0))
    return document, starts, path, config, config_path


def summarize(starts, bounds, footprint, generation):
    by_id = {
        policy["id"]: dict(
            scoredStarts=0, crossingBoxes=0, intersectingBoxes=0, observedStarts=0
        )
        for policy in generation["structurePolicy"]
    }
    for start in starts:
        counts = by_id.setdefault(
            start["id"],
            dict(
                scoredStarts=0, crossingBoxes=0, intersectingBoxes=0, observedStarts=0
            ),
        )
        counts["observedStarts"] += 1
        counts["scoredStarts"] += start["startInsideInterior"]
        counts["intersectingBoxes"] += start["intersectsInterior"]
        counts["crossingBoxes"] += (
            start["intersectsInterior"] and not start["startInsideInterior"]
        )
    scored = sum(row["scoredStarts"] for row in by_id.values())
    return dict(
        byId=by_id,
        counts=dict(
            scoredStarts=scored,
            observedStarts=len(starts),
            crossingBoxes=sum(row["crossingBoxes"] for row in by_id.values()),
            denominator="unique structure ID and start chunk within one world; census origins inside half-open scored bounds",
        ),
        scoredAreaColumns=(bounds["maxXExclusive"] - bounds["minX"])
        * (bounds["maxZExclusive"] - bounds["minZ"]),
        surveyedFootprint=deepcopy(footprint),
        generation=deepcopy(generation),
        nearestNeighbors=nearest_neighbors(starts, bounds, footprint),
    )


def _overlay(starts, bounds):
    width, height = (
        bounds["maxXExclusive"] - bounds["minX"],
        bounds["maxZExclusive"] - bounds["minZ"],
    )
    pixels = bytearray(bytes(COLORS["background"]) * (width * height))

    def put(x, z, color):
        if inside(bounds, x, z):
            offset = ((z - bounds["minZ"]) * width + x - bounds["minX"]) * 4
            pixels[offset : offset + 4] = bytes(color)

    for start in sorted(starts, key=lambda s: not s["startInsideInterior"]):
        if not start["intersectsInterior"]:
            continue
        box = start["bounds"]
        x0, z0, x1, z1 = (
            max(bounds["minX"], box["minX"]),
            max(bounds["minZ"], box["minZ"]),
            min(bounds["maxXExclusive"] - 1, box["maxXInclusive"]),
            min(bounds["maxZExclusive"] - 1, box["maxZInclusive"]),
        )
        color = COLORS["scoredBox" if start["startInsideInterior"] else "crossingBox"]
        for x in range(x0, x1 + 1):
            put(x, z0, color)
            put(x, z1, color)
        for z in range(z0, z1 + 1):
            put(x0, z, color)
            put(x1, z, color)
    for start in starts:
        if start["startInsideInterior"]:
            x, z = start["startChunkX"] * 16, start["startChunkZ"] * 16
            for offset in range(-2, 3):
                put(x + offset, z, COLORS["scoredOrigin"])
                put(x, z + offset, COLORS["scoredOrigin"])
    return rgba_png(width, height, pixels)


def write_analysis(output, retained, probe_dir, evidence, request, receipt, result):
    """Pin original records and retain a census even on a settings mismatch."""
    document, starts, source, config, config_source = load_evidence(
        retained, evidence, request, receipt
    )
    paths = []
    for name, path, reference in (
        ("starts.json", source, evidence["startRecords"]),
        (
            "monument-configuration.json",
            config_source,
            evidence["monumentConfiguration"],
        ),
    ):
        destination = probe_dir / name
        with (
            filesystem_path(destination).open("xb") as stream,
            filesystem_path(path).open("rb") as original,
        ):
            shutil.copyfileobj(original, stream)
        if digest(destination) != reference["sha256"]:
            raise ValueError("Structure evidence changed during publication")
        paths.append(destination)
    bounds, footprint = evidence["blockBounds"], evidence["surveyedFootprint"]
    summary = summarize(starts, bounds, footprint, evidence["generation"])
    overlay = probe_dir / "overlay.png"
    write_new(filesystem_path(overlay), _overlay(starts, bounds))
    paths.append(overlay)
    legend = dict(
        schemaVersion=1,
        kind="structures-map-legend",
        policyVersion=POLICY_VERSION,
        blockBounds=bounds,
        orientation="north-up; X east, Z south",
        pixelConvention="one block per pixel; origin marker spans at most five pixels",
        symbols=dict(
            scoredOrigin="dark blue cross: counted start chunk origin",
            scoredBox="light blue outline: box belonging to a counted origin",
            crossingBox="orange outline: overlapping box whose origin is outside scored bounds",
        ),
        colors={name: "#" + bytes(color[:3]).hex() for name, color in COLORS.items()},
        clipping="Boxes are clipped to scored bounds; an edge outline can be the clipping boundary, not a real structure edge.",
        interpretation="Inclusive boxes indicate possible overlap, not occupied structure blocks. Starts beyond the observed halo remain unknown.",
    )
    legend_path = probe_dir / "map-legend.json"
    atomic_json(legend_path, legend)
    paths.append(legend_path)
    report = probe_dir / "report.html"
    _write_report(report, summary, evidence)
    paths.append(report)
    start_link = _reference(output, probe_dir / "starts.json")
    groups = defaultdict(list)
    for start in starts:
        if start["startInsideInterior"]:
            groups[start["startChunkX"] * 16, start["startChunkZ"] * 16].append(
                deepcopy(start)
            )
    observations = [
        dict(
            x=x,
            z=z,
            recordType="structure-start",
            worldId=result["worldId"],
            phase=PHASE,
            clock=deepcopy(result["clock"]),
            values=dict(
                startCount=len(rows),
                intersectingBoxCount=sum(row["intersectsInterior"] for row in rows),
            ),
            details=dict(starts=rows),
            evidence=[start_link],
        )
        for (x, z), rows in sorted(groups.items())
    ]
    result.update(
        **summary,
        policyVersion=POLICY_VERSION,
        status="complete" if evidence["generation"]["settingsMatch"] else "failed",
        startRecords=start_link,
        monumentConfiguration=_reference(
            output, probe_dir / "monument-configuration.json"
        ),
        resolvedMonumentPlacement=deepcopy(config["structureSet"]["placement"]),
        resolvedMonumentBiomes=deepcopy(config["resolvedMonumentBiomes"]),
        resolvedOceanBiomes=deepcopy(config["resolvedOceanBiomes"]),
        fields=dict(
            startCount=dict(units="unique starts at this chunk origin"),
            intersectingBoxCount=dict(
                units="inclusive bounding boxes overlapping scored X/Z"
            ),
        ),
        observations=observations,
        maps=[_reference(output, path) for path in paths[2:]],
        evidence=result["evidence"] + [_reference(output, path) for path in paths],
        interpretation=legend["interpretation"],
        edgePolicy="Same-type halo starts inform distances; beyond nearest observed block edge is conservatively edge-censored. Missing neighbors remain null.",
    )
    if not evidence["generation"]["settingsMatch"]:
        result["error"] = (
            "Active structure generation settings differ from requested profile; observed starts are preserved."
        )
    size = 1
    for part in json.JSONEncoder(indent=2, allow_nan=False).iterencode(result):
        size += len(part.encode("utf-8"))
        if size > MAX_BYTES:
            raise ValueError("Structure result exceeds 32 MiB result-reader budget")


def _write_report(path, summary, evidence):
    rows = "".join(
        "<tr><td>"
        + escape(name)
        + "</td><td>"
        + str(row["scoredStarts"])
        + "</td><td>"
        + str(row["crossingBoxes"])
        + "</td><td>"
        + str(row["observedStarts"])
        + "</td></tr>"
        for name, row in summary["byId"].items()
    )
    generation = "disabled" if evidence["generation"]["disabled"] else "enabled"
    match = "matched" if evidence["generation"]["settingsMatch"] else "MISMATCHED"
    filesystem_path(path).write_text(
        """<!doctype html><html lang="en"><meta charset="utf-8"><title>Structure starts</title>
<style>body{font:16px system-ui;max-width:70rem;margin:2rem auto}img{image-rendering:pixelated;max-width:100%;min-width:320px}td,th{padding:.3rem;text-align:left}</style>
<h1>Observed structure starts</h1><p>North is up; each pixel is one block. Dark blue crosses count start chunk origins. Orange outlines show crossing boxes from outside the scored bounds; light blue outlines belong to counted origins. Boxes indicate possible overlap and are clipped at the map edge. Starts beyond the observed halo remain unknown.</p>
<img src="overlay.png" alt="North-up structure origins and crossing boxes"><table><tr><th>Structure ID</th><th>Counted origins</th><th>Crossing boxes</th><th>Observed starts</th></tr>"""
        + rows
        + "</table><p>Generation "
        + generation
        + "; settings "
        + match
        + """. Unexpected starts remain in the census.</p><p>Distances are between same-ID chunk origins and include observed halo candidates. Distances beyond the observed block edge are conservatively censored; no observed neighbor is null. A single start supplies no density or spacing distribution, and biome tags alone do not establish full monument eligibility.</p><p><a href="starts.json">Original start records</a> · <a href="monument-configuration.json">Resolved monument placement and biome tags</a> · <a href="map-legend.json">Legend</a> · <a href="result.json">Census and distances</a></p></html>""",
        encoding="utf-8",
    )
