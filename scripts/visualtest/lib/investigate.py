#!/usr/bin/env python3
"""Analyze retained world bundles for ``visualtest analyze``.

No terrain is changed, no image baseline is approved, and an incomplete investigation
never becomes a passing regression. This private backend uses only the Python
standard library; use ``python scripts/visualtest/cli.py analyze`` for discovery
and normal command-line use.
"""

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import gzip
import hashlib
import html
import json
import math
from pathlib import Path
import re
import sys
import time

from outcomes import explain_finding, metric_values
from bundle_identity import player_pack_identity, runtime_identity

ID = re.compile(r"[a-z0-9][a-z0-9-]{0,79}\Z")
WATER = {"minecraft:water", "minecraft:flowing_water"}


def read_json(path):
    opener = gzip.open if str(path).endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8-sig") as stream:
        return json.load(stream)


def sha256(path):
    with open(path, "rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def validate_columns(document, bounds):
    """Require complete north-up coverage with the parent's exact coordinates."""
    columns = document["columns"]
    width = bounds["maxXExclusive"] - bounds["minX"]
    depth = bounds["maxZExclusive"] - bounds["minZ"]
    if width <= 0 or depth <= 0 or len(columns) != width * depth:
        raise ValueError("Incomplete diagnostic column coverage")
    for i, column in enumerate(columns):
        if (column["x"], column["z"]) != (
            bounds["minX"] + i % width,
            bounds["minZ"] + i // width,
        ):
            raise ValueError(
                "Columns do not match the recorded north-up coordinate sequence"
            )
    if any(
        document["bounds"].get(k) != bounds[k]
        for k in ("minX", "minZ", "maxXExclusive", "maxZExclusive")
    ):
        raise ValueError("Column bounds differ from parent manifest")
    return columns, width, depth


def metadata_path(root, name):
    """Prefer immutable initial metadata when a live review has finalized."""
    retained = root / "review-baseline" / name
    return retained if retained.is_file() else root / name


def load_bundle(path):
    """Read a completed core-only observation without loading its saved world."""
    root = Path(path).resolve(strict=True)
    manifest = read_json(metadata_path(root, "manifest.json"))
    bounds = manifest["region"]["interior"]
    if not manifest["runtime"]["core_only"]:
        raise ValueError("Issue investigation requires the recorded core-only runtime")
    if not manifest["region"]["completion"]["complete"]:
        raise ValueError(
            "Issue investigation requires successfully generated declared chunks"
        )
    document = read_json(root / "data/columns.json.gz")
    columns, width, depth = validate_columns(document, bounds)
    if any(not c["biomeId"].startswith("minecraft:") for c in columns):
        raise ValueError("Non-vanilla sampled biome")
    source_path = root / "data/source-samples.json.gz"
    sources = None
    if source_path.is_file():
        sources = validate_columns(read_json(source_path), bounds)[0]
    return {
        "root": root,
        "manifest": manifest,
        "bounds": bounds,
        "columns": columns,
        "width": width,
        "depth": depth,
        "snapshotTick": document["snapshotTick"],
        "sources": sources,
    }


def inside(bounds, x, z):
    return (
        bounds["minX"] <= x < bounds["maxXExclusive"]
        and bounds["minZ"] <= z < bounds["maxZExclusive"]
    )


def point(column, bounds):
    return {
        "x": column["x"],
        "z": column["z"],
        "u": column["x"] - bounds["minX"],
        "v": column["z"] - bounds["minZ"],
    }


def _forward_neighbors(index, width, column_count):
    """Yield east/south neighbors so each shared column edge is visited once."""
    if index % width + 1 < width:
        yield index + 1
    if index + width < column_count:
        yield index + width


def monument_analysis(bundle):
    """Count actual scored starts and describe edge-censored neighbor distances."""
    b, columns = bundle["bounds"], bundle["columns"]
    structures = read_json(bundle["root"] / "data/structures.json")
    unique = {}
    for start in structures["starts"]:
        if start["id"] == "minecraft:monument":
            unique[(start["startChunkX"], start["startChunkZ"])] = start
    scored = [s for (x, z), s in sorted(unique.items()) if inside(b, x * 16, z * 16)]
    nearest = []
    for s in scored:
        x, z = s["startChunkX"] * 16, s["startChunkZ"] * 16
        choices = [
            (math.hypot(x - cx * 16, z - cz * 16), cx, cz)
            for cx, cz in unique
            if (cx, cz) != (s["startChunkX"], s["startChunkZ"])
        ]
        distance, cx, cz = min(choices) if choices else (None, None, None)
        edge = min(
            x - b["minX"],
            b["maxXExclusive"] - 1 - x,
            z - b["minZ"],
            b["maxZExclusive"] - 1 - z,
        )
        nearest.append(
            {
                "startChunkX": s["startChunkX"],
                "startChunkZ": s["startChunkZ"],
                "x": x,
                "z": z,
                "nearestDistanceBlocks": distance,
                "neighborStartChunkX": cx,
                "neighborStartChunkZ": cz,
                "distanceToScoredEdgeBlocks": edge,
                "edgeCensored": distance is None or distance > edge,
            }
        )
    eligible = sum(c["oceanMonumentBiomeEligible"] for c in columns)
    config_path = bundle["root"] / "configuration/vanilla-monument.json"
    config = read_json(config_path) if config_path.is_file() else None
    placement = config.get("structureSet", {}).get("placement") if config else None
    evidence = {
        "uniqueMonumentStartsInsideScoredBounds": len(scored),
        "uniqueMonumentStartsInSurveyedHalo": len(unique),
        "scoredAreaColumns": len(columns),
        "startsPerMillionGeneratedColumns": len(scored) * 1e6 / len(columns),
        "sampledEligibleOceanColumns": eligible,
        "sampledOceanColumns": sum(c["oceanBiome"] for c in columns),
        "sampledEligibleFraction": eligible / len(columns),
        "startsPerMillionSampledEligibleColumns": (
            len(scored) * 1e6 / eligible if eligible else None
        ),
        "scoredStarts": scored,
        "nearestNeighbors": nearest,
        "resolvedPlacement": placement,
        "eligibilityInterpretation": structures.get("eligibilityContext"),
        "edgePolicy": (
            "Only start chunk origins inside half-open scored bounds count. Halo "
            "starts "
            "only inform nearest neighbors. Footprints may cross edges; starts "
            "outside the "
            "surveyed halo are unobserved."
        ),
        "expectation": (
            "Resolved vanilla placement and full-radius biome predicate govern starts; "
            "sampled column eligibility is descriptive and cannot supply an expected "
            "density."
        ),
    }
    gaps = [
        (
            "Historical seed, exact profile, source bytes and loader/mod versions are "
            "unavailable; this remains issue-inspired."
        ),
        "A scene-specific excess-density expectation has not been verified; no "
        "passing regression is asserted.",
    ]
    if len(scored) < 2:
        gaps.append(
            "Fewer than two scored monument starts: insufficient sample for a "
            "scored nearest-neighbor distribution."
        )
    if not eligible:
        gaps.append(
            "No eligible sampled monument biome coverage: this scene cannot judge"
            " monument excess."
        )
    if config is None:
        gaps.append(
            "Resolved vanilla placement/biome configuration was not archived by "
            "this earlier run."
        )
    candidate = None
    if scored:
        s = scored[0]
        x, z = s["startChunkX"] * 16, s["startChunkZ"] * 16
        candidate = columns[(z - b["minZ"]) * bundle["width"] + x - b["minX"]]
    return evidence, gaps, candidate, scored


def coast_analysis(bundle):
    """Rank actual ground transitions as inspection leads, not terrain defects."""
    columns, width, b = bundle["columns"], bundle["width"], bundle["bounds"]
    candidates = []
    histogram, boundary_histogram = Counter(), Counter()
    source_differences = []
    for i, a in enumerate(columns):
        if bundle["sources"] and a["groundY"] is not None:
            source_differences.append(
                a["groundY"] - bundle["sources"][i]["effectiveSolidTopY"]
            )
        for j in _forward_neighbors(i, width, len(columns)):
            c = columns[j]
            if a["groundY"] is None or c["groundY"] is None:
                continue
            step = abs(a["groundY"] - c["groundY"])
            boundary = a["x"] // 16 != c["x"] // 16 or a["z"] // 16 != c["z"] // 16
            histogram[step] += 1
            if boundary:
                boundary_histogram[step] += 1
            wet_edge = (a["waterTopY"] is None) != (c["waterTopY"] is None)
            if wet_edge or step:
                candidates.append(
                    {
                        "a": point(a, b),
                        "b": point(c, b),
                        "groundStep": step,
                        "chunkBoundary": boundary,
                        "selectedWaterEdge": wet_edge,
                        "aGroundY": a["groundY"],
                        "bGroundY": c["groundY"],
                        "aWaterTopY": a["waterTopY"],
                        "bWaterTopY": c["waterTopY"],
                        "aFloorY": a["waterFloorY"],
                        "bFloorY": c["waterFloorY"],
                        "aBiome": a["biomeId"],
                        "bBiome": c["biomeId"],
                    }
                )
    candidates.sort(
        key=lambda v: (v["groundStep"], v["selectedWaterEdge"], v["chunkBoundary"]),
        reverse=True,
    )
    evidence = {
        "groundStepHistogram": dict(sorted(histogram.items())),
        "chunkBoundaryGroundStepHistogram": dict(sorted(boundary_histogram.items())),
        "selectedWaterColumns": sum(c["waterTopY"] is not None for c in columns),
        "largestMeasuredTransitions": candidates[:32],
        "groundMinusSourceSolidTopRange": (
            [min(source_differences), max(source_differences)]
            if source_differences
            else None
        ),
        "sourceSamplingPresent": bundle["sources"] is not None,
        "interpretation": (
            "Ranked transitions are observation leads, not defects. Legitimate relief, "
            "structures, cover selection, source shape, recovery and water repair need "
            "separate review; no universal height threshold is imposed."
        ),
    }
    gaps = [
        "Historical seed, zoom and full profile remain unknown; HUD coordinates "
        "are not converted to geography.",
        (
            "Source recovery application per column is not instrumented; "
            "configured rules "
            "and cache identities are supporting evidence."
        ),
        (
            "A client view and matched-input generation-order/zoom comparison are"
            " required "
            "before attributing a coastal defect."
        ),
    ]
    if not candidates:
        gaps.append(
            "No known-ground transitions or selected water edges occur in these bounds."
        )
    if not bundle["sources"]:
        gaps.append(
            "This earlier run has no separate production source-sampling references."
        )
    candidate = None
    if candidates:
        p = candidates[0]["a"]
        candidate = columns[p["v"] * width + p["u"]]
    return evidence, gaps, candidate, []


def fluid_components(bundle):
    """Join water-bearing intervals through shared voxel faces.

    Touching intervals in one column share a vertical face. Neighboring columns
    need overlapping voxel heights. Flowing and waterlogged cells are included
    as adjacency only: collision shapes and hydraulic passages are unmeasured.
    """
    # Nodes retain column index, inclusive bottom, exclusive top, and raw interval.
    nodes, by_column = [], defaultdict(list)
    for i, column in enumerate(bundle["columns"]):
        for interval in column["fluidIntervals"]:
            if interval["fluidId"] in WATER:
                a, b = interval["minY"], interval["maxYExclusive"]
                if a >= b:
                    raise ValueError("Invalid fluid interval")
                n = len(nodes)
                nodes.append((i, a, b, interval))
                by_column[i].append(n)
    parent = list(range(len(nodes)))

    def find(n):
        while parent[n] != n:
            parent[n] = parent[parent[n]]
            n = parent[n]
        return n

    def union(a, b):
        a, b = find(a), find(b)
        if a != b:
            parent[b] = a

    width = bundle["width"]
    for i, group in by_column.items():
        for j, a in enumerate(group):
            for c in group[j + 1 :]:
                if max(nodes[a][1], nodes[c][1]) <= min(nodes[a][2], nodes[c][2]):
                    union(a, c)  # adjacent intervals at same X/Z share a vertical face
        for k in _forward_neighbors(i, width, len(bundle["columns"])):
            for a in group:
                for c in by_column.get(k, []):
                    if max(nodes[a][1], nodes[c][1]) < min(nodes[a][2], nodes[c][2]):
                        union(a, c)  # horizontal adjacency requires a common voxel Y
    groups = defaultdict(list)
    for n in range(len(nodes)):
        groups[find(n)].append(nodes[n])
    components = []
    for group in groups.values():
        column_ids = {n[0] for n in group}
        points = [bundle["columns"][i] for i in column_ids]
        edge = any(
            c["x"] in (bundle["bounds"]["minX"], bundle["bounds"]["maxXExclusive"] - 1)
            or c["z"]
            in (bundle["bounds"]["minZ"], bundle["bounds"]["maxZExclusive"] - 1)
            for c in points
        )
        connected = any(
            bundle["columns"][i]["waterTopY"] is not None
            and low <= bundle["columns"][i]["waterTopY"] < high
            for i, low, high, _ in group
        )
        underground = [
            (i, low, high, f)
            for i, low, high, f in group
            if bundle["columns"][i]["groundY"] is not None
            and low < bundle["columns"][i]["groundY"]
        ]
        violations = []
        if bundle["sources"]:
            for i, low, high, interval in underground:
                ceiling = bundle["sources"][i]["permittedWaterCeilingY"]
                if high - 1 > ceiling:
                    violations.append(
                        {
                            **point(bundle["columns"][i], bundle["bounds"]),
                            "waterMaxY": high - 1,
                            "ceilingY": ceiling,
                            "source": interval["source"],
                            "waterlogged": interval["waterlogged"],
                        }
                    )
        components.append(
            {
                "waterVoxels": sum(high - low for _, low, high, _ in group),
                "columns": len(points),
                "minY": min(n[1] for n in group),
                "maxYExclusive": max(n[2] for n in group),
                "touchesDiagnosticEdge": edge,
                "boundaryInterpretation": (
                    "unresolved beyond diagnostic bounds"
                    if edge
                    else "water-bearing-cell adjacency contained; dry-passage and "
                    "hydraulic connectivity unobserved"
                ),
                "sharesCellAdjacencyWithSelectedSurfaceWater": connected,
                "undergroundWaterIntervals": len(underground),
                "sourceWaterVoxels": sum(
                    high - low for _, low, high, f in group if f["source"]
                ),
                "flowingWaterVoxels": sum(
                    high - low for _, low, high, f in group if not f["source"]
                ),
                "waterloggedVoxels": sum(
                    high - low for _, low, high, f in group if f["waterlogged"]
                ),
                "countUnit": (
                    "Minecraft block cells containing water, not a measurement "
                    "of liquid volume"
                ),
                "connectivityMeaning": (
                    "Adjacency only: waterlogged collision shapes, source/flowing"
                    " type semantics, "
                    "fluid height and permitted propagated head are not resolved;"
                    " this cannot prove"
                    " a hydraulic path"
                ),
                "ceilingExceedanceLeads": violations[:32],
                "ceilingExceedanceCount": len(violations),
                "representative": {
                    **point(
                        bundle["columns"][
                            underground[0][0] if underground else group[0][0]
                        ],
                        bundle["bounds"],
                    ),
                    "y": underground[0][1] if underground else group[0][1],
                },
            }
        )
    return sorted(
        components,
        key=lambda c: (c["undergroundWaterIntervals"], c["waterVoxels"]),
        reverse=True,
    )


def select_cave_boundary(bundle, mask, y):
    """Find an AIR camera with a measured horizontal ray toward plain water."""
    ("Choose a measured air eye cell with an unobstructed cardinal ray to plain water.")
    width, depth, bounds = bundle["width"], bundle["depth"], bundle["bounds"]
    halo = bundle["manifest"].get("region", {}).get("halo")
    best = None
    for i, cell in enumerate(mask):
        column = bundle["columns"][i]
        if cell != 0 or column["groundY"] is None or y >= column["groundY"]:
            continue
        u, v = i % width, i // width
        if halo and (
            column["x"] // 16 - 4 < halo["minX"] // 16
            or column["x"] // 16 + 4 > (halo["maxXExclusive"] - 1) // 16
            or column["z"] // 16 - 4 < halo["minZ"] // 16
            or column["z"] // 16 + 4 > (halo["maxZExclusive"] - 1) // 16
        ):
            continue
        local_air = sum(
            mask[z * width + x] == 0
            for z in range(max(0, v - 2), min(depth, v + 3))
            for x in range(max(0, u - 2), min(width, u + 3))
        )
        near_air = sum(
            mask[z * width + x] == 0
            for z in range(max(0, v - 1), min(depth, v + 2))
            for x in range(max(0, u - 1), min(width, u + 2))
        )
        for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            for distance in range(1, 7):
                tx, tz = u + dx * distance, v + dz * distance
                if not (0 <= tx < width and 0 <= tz < depth):
                    break
                j = tz * width + tx
                if mask[j] == 0:
                    continue
                if mask[j] == 2 and distance >= 2:
                    target = bundle["columns"][j]
                    plain_water = any(
                        f["minY"] <= y < f["maxYExclusive"]
                        and f["fluidId"] in WATER
                        and f["blockId"] == "minecraft:water"
                        and not f["waterlogged"]
                        for f in target["fluidIntervals"]
                    )
                    if plain_water:
                        score = [local_air, near_air, -abs(distance - 4)]
                        if best is None or score > best["score"]:
                            best = {
                                "sliceY": y,
                                "snapshotTick": bundle["snapshotTick"],
                                "score": score,
                                "localAirCells5x5": local_air,
                                "localAirCells3x3": near_air,
                                "distanceBlocks": distance,
                                "cameraEye": {
                                    "x": column["x"] + 0.5,
                                    "y": y + 0.5,
                                    "z": column["z"] + 0.5,
                                },
                                "target": {
                                    "x": target["x"] + 0.5,
                                    "y": y + 0.5,
                                    "z": target["z"] + 0.5,
                                },
                                "cameraPixelBlock": point(column, bounds),
                                "targetPixelBlock": point(target, bounds),
                                "linePolicy": (
                                    "Cardinal horizontal ray: all intermediate "
                                    "snapshot cells are AIR; target is "
                                    "actual non-waterlogged minecraft:water, 2..6"
                                    " blocks away. Vertical room and "
                                    "later fluid state are not assumed."
                                ),
                            }
                # Non-air ends the ray, including rejected waterlogged targets.
                break
    return best


def select_section_boundary(bundle, mask, policy):
    """Find a downward AIR-to-water ray in the single full-height section."""
    """Use measured full-height X/Y section to place an air camera above plain water."""
    width = bundle["width"]
    min_y, max_y, section_z = (
        policy["sectionMinY"],
        policy["sectionMaxYExclusive"],
        policy["sectionZ"],
    )
    height = max_y - min_y
    if len(mask) != width * height or any(cell > 5 for cell in mask):
        raise ValueError("Invalid full-height vertical section mask")
    v = section_z - bundle["bounds"]["minZ"]
    if not 0 <= v < bundle["depth"]:
        raise ValueError("Vertical section falls outside measured columns")
    halo = bundle["manifest"].get("region", {}).get("halo")
    best = None
    for u in range(width):
        column = bundle["columns"][v * width + u]
        if halo and (
            column["x"] // 16 - 4 < halo["minX"] // 16
            or column["x"] // 16 + 4 > (halo["maxXExclusive"] - 1) // 16
            or section_z // 16 - 4 < halo["minZ"] // 16
            or section_z // 16 + 4 > (halo["maxZExclusive"] - 1) // 16
        ):
            continue
        for row in range(1, height):
            if mask[row * width + u] != 2:
                continue
            water_y = max_y - 1 - row
            plain_water = any(
                f["minY"] <= water_y < f["maxYExclusive"]
                and f["fluidId"] in WATER
                and f["blockId"] == "minecraft:water"
                and not f["waterlogged"]
                for f in column["fluidIntervals"]
            )
            if not plain_water:
                continue
            for distance in range(1, 7):
                camera_row = row - distance
                if camera_row < 0 or mask[camera_row * width + u] != 0:
                    break
                camera_y = max_y - 1 - camera_row
                if (
                    distance < 2
                    or column["groundY"] is None
                    or camera_y >= column["groundY"]
                ):
                    continue
                local_air = sum(
                    mask[r * width + x] == 0
                    for r in range(max(0, camera_row - 2), min(height, camera_row + 3))
                    for x in range(max(0, u - 2), min(width, u + 3))
                )
                near_air = sum(
                    mask[r * width + x] == 0
                    for r in range(max(0, camera_row - 1), min(height, camera_row + 2))
                    for x in range(max(0, u - 1), min(width, u + 2))
                )
                score = [local_air, near_air, -abs(distance - 4)]
                if best is None or score > best["score"]:
                    best = {
                        "viewSource": "vertical-section",
                        "sectionZ": section_z,
                        "snapshotTick": bundle["snapshotTick"],
                        "score": score,
                        "localAirCells5x5": local_air,
                        "localAirCells3x3": near_air,
                        "roomPlane": (
                            "X/Y at recorded sectionZ; adjacent Z room is unmeasured"
                        ),
                        "distanceBlocks": distance,
                        "cameraEye": {
                            "x": column["x"] + 0.5,
                            "y": camera_y + 0.5,
                            "z": section_z + 0.5,
                        },
                        "target": {
                            "x": column["x"] + 0.5,
                            "y": water_y + 0.5,
                            "z": section_z + 0.5,
                        },
                        "cameraPixelBlock": point(column, bundle["bounds"]),
                        "targetPixelBlock": point(column, bundle["bounds"]),
                        "linePolicy": (
                            "Vertical downward ray: all intermediate snapshot "
                            "cells are AIR; target is "
                            "actual non-waterlogged minecraft:water, 2..6 blocks "
                            "below the eye. Visibility "
                            "remains a hypothesis until a client image confirms "
                            "it; later fluid state may "
                            "differ."
                        ),
                    }
    return best


def select_air_chamber(bundle, mask, y):
    """Select roomy AIR context when no measured water-boundary view exists."""
    """Find useful cave context without claiming an air/water boundary exists."""
    width, depth, bounds = bundle["width"], bundle["depth"], bundle["bounds"]
    halo = bundle["manifest"].get("region", {}).get("halo")
    best = None
    for i, cell in enumerate(mask):
        column = bundle["columns"][i]
        if cell != 0 or column["groundY"] is None or y >= column["groundY"]:
            continue
        if halo and (
            column["x"] // 16 - 4 < halo["minX"] // 16
            or column["x"] // 16 + 4 > (halo["maxXExclusive"] - 1) // 16
            or column["z"] // 16 - 4 < halo["minZ"] // 16
            or column["z"] // 16 + 4 > (halo["maxZExclusive"] - 1) // 16
        ):
            continue
        u, v = i % width, i // width
        room = sum(
            mask[z * width + x] == 0
            for z in range(max(0, v - 2), min(depth, v + 3))
            for x in range(max(0, u - 2), min(width, u + 3))
        )
        for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            for distance in range(1, 7):
                tx, tz = u + dx * distance, v + dz * distance
                if (
                    not (0 <= tx < width and 0 <= tz < depth)
                    or mask[tz * width + tx] != 0
                ):
                    break
                if distance < 2:
                    continue
                score = [room, distance]
                if best is None or score > best["score"]:
                    target = bundle["columns"][tz * width + tx]
                    best = {
                        "viewSource": "horizontal-slice-air-chamber",
                        "viewKind": "air-chamber-context",
                        "sliceY": y,
                        "snapshotTick": bundle["snapshotTick"],
                        "score": score,
                        "localAirCells5x5": room,
                        "distanceBlocks": distance,
                        "cameraEye": {
                            "x": column["x"] + 0.5,
                            "y": y + 0.5,
                            "z": column["z"] + 0.5,
                        },
                        "target": {
                            "x": target["x"] + 0.5,
                            "y": y + 0.5,
                            "z": target["z"] + 0.5,
                        },
                        "cameraPixelBlock": point(column, bounds),
                        "targetPixelBlock": point(target, bounds),
                        "linePolicy": (
                            "Camera, target and intervening horizontal slice "
                            "cells are measured AIR below "
                            "ground. This is cave context only; no air/water "
                            "boundary or hydraulic "
                            "connection is verified. Vertical clearance and later"
                            " fluid state remain "
                            "unmeasured."
                        ),
                    }
    return best


def cave_analysis(bundle):
    """Describe observed fluid cells and select an explicitly limited camera lead."""
    components = fluid_components(bundle)
    underground = [c for c in components if c["undergroundWaterIntervals"]]
    policy_path = bundle["root"] / "data/cave-slices/policy.json"
    slices = []
    boundary_view = None
    chamber_view = None
    policy = read_json(policy_path)
    section = (bundle["root"] / "data/vertical-section.bin").read_bytes()
    boundary_view = select_section_boundary(bundle, section, policy)
    for y in policy["sliceY"]:
        path = bundle["root"] / f"data/cave-slices/y-{y}.bin"
        mask = path.read_bytes()
        if len(mask) != len(bundle["columns"]) or any(v > 5 for v in mask):
            raise ValueError("Invalid fixed-Y cave mask")
        selected_view = select_cave_boundary(bundle, mask, y)
        if selected_view and (
            boundary_view is None or selected_view["score"] > boundary_view["score"]
        ):
            boundary_view = selected_view
        selected_chamber = select_air_chamber(bundle, mask, y)
        if selected_chamber and (
            chamber_view is None or selected_chamber["score"] > chamber_view["score"]
        ):
            chamber_view = selected_chamber
        buried_air = [
            i
            for i, v in enumerate(mask)
            if v == 0
            and bundle["columns"][i]["groundY"] is not None
            and y < bundle["columns"][i]["groundY"]
        ]
        slices.append(
            {
                "y": y,
                "maskCounts": dict(Counter(mask)),
                "buriedAirSamples": len(buried_air),
                "sha256": sha256(path),
                "firstBuriedAir": (
                    {
                        **point(bundle["columns"][buried_air[0]], bundle["bounds"]),
                        "y": y,
                    }
                    if buried_air
                    else None
                ),
            }
        )
    evidence = {
        "snapshotTick": bundle["snapshotTick"],
        "waterComponents": components[:128],
        "waterComponentCount": len(components),
        "undergroundWaterComponentCount": len(underground),
        "undergroundWaterIntervalCount": sum(
            c["undergroundWaterIntervals"] for c in components
        ),
        "diagnosticEdgeComponentCount": sum(
            c["touchesDiagnosticEdge"] for c in components
        ),
        "retainedComponentDetailLimit": 128,
        "fixedYSlices": slices,
        "preferredBoundaryView": boundary_view,
        "fallbackAirView": chamber_view if boundary_view is None else None,
        "connectivityPolicy": (
            "Six-face adjacency of actual water-bearing block cells reconstructed from "
            "intervals. Waterlogged cells are included but their collision shapes/flow "
            "paths are unmeasured. A component is not a verified hydraulic path. Air "
            "passages are observed only on slices/section; containment cannot "
            "classify a "
            "cave as sealed."
        ),
        "ceilingInterpretation": (
            "Source ceiling exceedances are review leads: aquifer/lava modes, "
            "source/flowing/waterlogged state and water-head connectivity must be"
            " checked. "
            "No universal all-water ceiling assertion."
        ),
        "generationRepairScope": (
            "Production cave-water repair propagates within each chunk from actual "
            "surface-fluid seeds; this later observed cross-chunk cell-adjacency "
            "graph does"
            " not reconstruct its generation-time path or later fluid updates."
        ),
        "otherFluids": dict(
            Counter(
                f["fluidId"]
                for c in bundle["columns"]
                for f in c["fluidIntervals"]
                if f["fluidId"] not in WATER
            )
        ),
    }
    gaps = [
        (
            "Historical cave seed, zoom and options are unknown; coastline and "
            "cave-water "
            "reports remain separate investigations."
        ),
        (
            "Dry-passage three-dimensional connectivity is not fully exported; a "
            "component "
            "exiting measured bounds is unresolved, never sealed."
        ),
        (
            "Water-bearing-cell adjacency includes waterlogged blocks and both "
            "source/flowing states; block shapes, generation-repair fluid type "
            "matching and"
            " hydraulic propagation are not measured."
        ),
        (
            "A scene-specific hydraulic expectation, client view, fluid mode/order "
            "comparisons and explicit tick-age comparison remain required."
        ),
    ]
    gaps.append(
        (
            "Boundary camera/target cells are measured at snapshot tick; later "
            "fluid ticks "
            "or state changes can alter the live view, and a useful image is not "
            "guaranteed."
        )
    )
    if not underground and not any(s["buriedAirSamples"] for s in slices):
        gaps.append(
            "Empty buried cave sample: this scene cannot establish cave flooding "
            "correctness."
        )
    if bundle["sources"] is None:
        gaps.append(
            "Per-column permitted water ceilings were not archived by this earlier run."
        )
    candidate = None
    pose_y = None
    if boundary_view:
        p = boundary_view["targetPixelBlock"]
        candidate = bundle["columns"][p["v"] * bundle["width"] + p["u"]]
        pose_y = boundary_view["target"]["y"]
    elif chamber_view:
        p = chamber_view["targetPixelBlock"]
        candidate = bundle["columns"][p["v"] * bundle["width"] + p["u"]]
        pose_y = chamber_view["target"]["y"]
    elif underground:
        p = underground[0]["representative"]
        candidate = bundle["columns"][p["v"] * bundle["width"] + p["u"]]
        pose_y = p["y"] + 0.5
    else:
        air = next((s["firstBuriedAir"] for s in slices if s["firstBuriedAir"]), None)
        if air:
            candidate = bundle["columns"][air["v"] * bundle["width"] + air["u"]]
            pose_y = air["y"] + 0.5
    if boundary_view is None:
        gaps.append(
            (
                "No measured AIR-to-plain-water boundary with a 2..6 block clear "
                "horizontal "
                "slice or downward section ray and permitted camera footprint was"
                " found. A "
                "spacious AIR-chamber view is context only; water "
                "boundary/hydraulic visibility"
                " remains unresolved."
            )
        )
    return evidence, gaps, candidate, pose_y


def compare_bundles(a, b):
    """Check matched-input comparability; a comparable pair is not a regression pass."""
    ma, mb = a["manifest"], b["manifest"]
    reasons = []
    for key in ("requestedSeed", "resolvedPresetSha256", "mappingRecoveryAssets"):
        if key not in ma or key not in mb or ma[key] != mb[key]:
            reasons.append(f"Different or missing {key}")
    runtimes = [manifest.get("runtime", {}) for manifest in (ma, mb)]
    identities = [
        runtime_identity(runtime.get("contentFingerprints")) for runtime in runtimes
    ]
    if identities[0] is None or identities[1] is None or identities[0] != identities[1]:
        reasons.append("Different or unverified runtime content fingerprints")
    for key in ("java_version", "java_vendor"):
        if not runtimes[0].get(key) or runtimes[0].get(key) != runtimes[1].get(key):
            reasons.append(f"Different or missing runtime {key}")
    properties = [manifest.get("serverProperties") for manifest in (ma, mb)]
    if (
        any(
            not isinstance(value, dict)
            or type(value.get("generate-structures")) is not bool
            for value in properties
        )
        or properties[0] != properties[1]
    ):
        reasons.append("Different or missing server properties (including structures)")
    packs = [
        player_pack_identity(manifest.get("configurationSource"))
        for manifest in (ma, mb)
    ]
    if packs[0] is None or packs[1] is None or packs[0] != packs[1]:
        reasons.append("Different or missing enabled player-pack order/content hashes")
    for key in ("dimension_min_y", "dimension_height"):
        values = [manifest.get("world", {}).get(key) for manifest in (ma, mb)]
        if any(type(value) is not int for value in values) or values[0] != values[1]:
            reasons.append(f"Different or missing {key}")
    halos = [manifest.get("region", {}).get("halo") for manifest in (ma, mb)]
    if not halos[0] or not halos[1] or halos[0] != halos[1]:
        reasons.append("Different or missing generated halo bounds")
    for key in ("extractionPolicyVersion", "paletteVersion", "policies"):
        values = [manifest.get("diagnostics", {}).get(key) for manifest in (ma, mb)]
        if values[0] is None or values[1] is None or values[0] != values[1]:
            reasons.append(f"Different or missing diagnostic {key}")
    if a["bounds"] != b["bounds"]:
        reasons.append("Different scored bounds")
    fa = {f["path"]: f["sha256"] for f in ma.get("data", {}).get("after", [])}
    fb = {f["path"]: f["sha256"] for f in mb.get("data", {}).get("after", [])}
    if not fa or fa != fb:
        reasons.append(
            "Conservative source-cache inventories differ or are missing; exact "
            "consumed input identity is unproven"
        )
    if a["sources"] is None or b["sources"] is None or a["sources"] != b["sources"]:
        reasons.append("Production source-sampling references differ or are missing")
    fields = (
        "groundY",
        "waterTopY",
        "waterFloorY",
        "surfaceWater",
        "biomeId",
        "fluidIntervals",
    )
    differences = (
        {
            field: sum(
                c.get(field) != d.get(field) for c, d in zip(a["columns"], b["columns"])
            )
            for field in fields
        }
        if a["bounds"] == b["bounds"]
        else None
    )
    return {
        "otherRunId": mb["runId"],
        "status": "not-comparable" if reasons else "passed",
        "reasons": reasons,
        "differentColumns": differences,
        "requestOrders": [
            ma["region"].get("requestOrder"),
            mb["region"].get("requestOrder"),
        ],
        "snapshotTicks": [a["snapshotTick"], b["snapshotTick"]],
        "interpretation": (
            "Comparability only. Different observation ages and live fluid ticks "
            "can alter "
            "state; matching bytes do not approve an issue regression."
        ),
    }


def request_for(bundle, finding_id, column, target_y=None, camera_eye=None):
    """Build a feet-based camera request whose 9x9 footprint stays in the halo."""
    if column is None:
        return None
    underground = target_y is not None
    if underground:
        # The measured point is the center of an actual buried water/air cell.
        # Requests place player feet; put the spectator eye inside that cell.
        y = (camera_eye["y"] if camera_eye else target_y) - 1.62
    else:
        heights = [
            column.get(k)
            for k in ("visibleY", "groundY", "waterTopY")
            if column.get(k) is not None
        ]
        if not heights:
            return None
        y = max(heights) + 12
    camera_x, camera_z = column["x"] + 0.5, column["z"] + 0.5
    if camera_eye:
        camera_x, camera_z = camera_eye["x"], camera_eye["z"]
    region = bundle["manifest"].get("region", {})
    halo = region.get("halo")
    if halo:
        min_cx, max_cx = halo["minX"] // 16 + 4, (halo["maxXExclusive"] - 1) // 16 - 4
        min_cz, max_cz = halo["minZ"] // 16 + 4, (halo["maxZExclusive"] - 1) // 16 - 4
        if min_cx > max_cx or min_cz > max_cz:
            return None
        camera_x = max(min_cx * 16 + 0.5, min(camera_x, max_cx * 16 + 15.5))
        camera_z = max(min_cz * 16 + 0.5, min(camera_z, max_cz * 16 + 15.5))
    if not underground:
        target_y = column.get("waterTopY")
        if target_y is None:
            target_y = column.get("groundY")
        if target_y is None:
            target_y = y
    dx, dz = column["x"] + 0.5 - camera_x, column["z"] + 0.5 - camera_z
    yaw = math.degrees(math.atan2(-dx, dz)) if dx or dz else 180
    # Requested Y is player feet; standing spectator camera is 1.62 blocks above it.
    eye_y = camera_eye["y"] if camera_eye else target_y if underground else y + 1.62
    pitch = math.degrees(math.atan2(eye_y - target_y, math.hypot(dx, dz)))
    request = {
        "schemaVersion": 1,
        "requestId": finding_id,
        "parentRunId": bundle["manifest"]["runId"],
        "captureId": finding_id,
        "dimension": "minecraft:overworld",
        "position": {"x": camera_x, "y": y, "z": camera_z},
        "yaw": yaw,
        "pitch": pitch,
        "width": 1280,
        "height": 720,
        "reason": (
            f"Inspect measured target ({column['x']},{target_y},{column['z']}) "
            f"at north-up pixel ({column['x'] - bundle['bounds']['minX']},"
            f"{column['z'] - bundle['bounds']['minZ']}); camera clamped to retain "
            "the declared four-chunk footprint"
        ),
    }
    if underground:
        request["presentation"] = {"nightVision": True}
        request["reason"] += (
            "; target Y is cell center, requested Y is player feet, spectator eye "
            "offset=1.62; night vision is a recorded presentation control"
        )
    if camera_eye:
        request["reason"] += (
            f"; measured AIR camera eye=({camera_eye['x']},{camera_eye['y']},"
            f"{camera_eye['z']}) faces a separate measured target; intervening "
            f"diagnostic cells were AIR at snapshot tick {bundle['snapshotTick']}, "
            "later fluid state may differ"
        )
    return request


def link_receipt(bundle, receipt_path, expected_request):
    """Require a passed, verified image of the exact proposed parent and pose."""
    path = Path(receipt_path).resolve(strict=True)
    if not path.is_relative_to(bundle["root"] / "capture-sessions"):
        raise ValueError(
            "Receipt must belong to this parent's capture-sessions directory"
        )
    receipt = read_json(path)
    if (
        receipt["parentRunId"] != bundle["manifest"]["runId"]
        or receipt["status"] != "passed"
        or not receipt.get("terminal")
        or not receipt.get("imageWriteComplete")
    ):
        raise ValueError("Receipt is unsuccessful or belongs to another parent")
    if (
        path.name != "receipt.json"
        or path.parent.parent != bundle["root"] / "capture-sessions"
        or path.parent.name != receipt["captureSessionId"]
    ):
        raise ValueError("Receipt identity differs from its owning capture session")
    if expected_request is None:
        raise ValueError(
            "This finding has no measured coordinate/request to correlate with a "
            "capture"
        )
    requested, actual = receipt["requested"], receipt["actual"]
    if (
        requested["requestId"] != receipt["requestId"]
        or requested["captureId"] != receipt["captureId"]
    ):
        raise ValueError("Receipt request/capture correlation differs")
    if requested.get("presentation", {}) != expected_request.get("presentation", {}):
        raise ValueError(
            "Capture presentation differs from the selected finding request"
        )
    if (
        expected_request.get("presentation", {}).get("nightVision")
        and "nightVision" in actual
        and actual["nightVision"] is not True
    ):
        raise ValueError(
            "Actual night vision does not match the selected finding presentation"
        )
    for key in ("dimension", "width", "height"):
        if (
            requested[key] != expected_request[key]
            or actual[key] != expected_request[key]
        ):
            raise ValueError(
                "Capture dimension/resolution differs from the selected finding request"
            )
    for axis in ("x", "y", "z"):
        expected = expected_request["position"][axis]
        if not math.isclose(
            requested["position"][axis], expected, rel_tol=0, abs_tol=1e-6
        ) or not math.isclose(
            actual["position"][axis], expected, rel_tol=0, abs_tol=0.01
        ):
            raise ValueError(
                "Capture pose differs from the selected measured finding coordinate"
            )
    for angle in ("yaw", "pitch"):
        if (
            not math.isfinite(requested[angle])
            or not math.isfinite(actual[angle])
            or abs(math.remainder(requested[angle] - expected_request[angle], 360))
            > 0.01
            or abs(math.remainder(actual[angle] - expected_request[angle], 360)) > 0.01
        ):
            raise ValueError(
                "Capture orientation differs from the selected measured finding target"
            )
    image = (bundle["root"] / receipt["imagePath"]).resolve(strict=True)
    if not image.is_relative_to(path.parent) or sha256(image) != receipt["sha256"]:
        raise ValueError(
            "Capture image escaped its session or differs from receipt hash"
        )
    return {
        "path": path.relative_to(bundle["root"]).as_posix(),
        "sha256": sha256(path),
        "requestId": receipt["requestId"],
        "captureSessionId": receipt["captureSessionId"],
        "captureId": receipt["captureId"],
        "status": receipt["status"],
        "usefulness": receipt.get("usefulness"),
        "renderedCamera": receipt.get("renderedCamera"),
        "actual": receipt.get("actual"),
        "imagePath": receipt["imagePath"],
        "imageSha256": receipt["sha256"],
    }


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


def candidate_regression(bundle, case):
    """Retain a measurement lead without approving a regression expectation."""
    expectations = {
        "monuments": [
            (
                "Verify a scene-specific density/spacing expectation from "
                "resolved vanilla "
                "placement and full-radius eligibility, with an adequate scored "
                "sample; no "
                "universal count is supplied."
            )
        ],
        "coast": [
            (
                "Verify the selected geographic feature/source-recovery behavior and a "
                "scene-specific continuity expectation; legitimate relief must "
                "remain allowed."
            )
        ],
        "cave": [
            (
                "Verify the selected opening's hydraulic connection, propagated "
                "local water "
                "head and fluid-mode semantics; dry passage geometry and "
                "boundary-truncated "
                "connectivity remain unresolved."
            )
        ],
    }
    setup_gaps = [
        (
            "Historical seed, complete profile, source bytes and version/runtime "
            "identity "
            "are not established; this scene remains issue-inspired."
        ),
        (
            "Matched fresh-world request-order and observation-age controls "
            "require review "
            "before a generation regression can pass."
        ),
    ]
    if bundle["sources"] is None:
        setup_gaps.append(
            "This run lacks separate production source-reference samples and "
            "local repair ceilings."
        )
    manifest = bundle["manifest"]
    return {
        "schemaVersion": 1,
        "case": case,
        "status": "unverified",
        "eligibleForAutomatedPass": False,
        "setup": {
            "runId": manifest["runId"],
            "scenarioId": manifest["scenarioId"],
            "seed": manifest.get("requestedSeed"),
            "resolvedPresetSha256": manifest.get("resolvedPresetSha256"),
            "blockBounds": bundle["bounds"],
            "snapshotTick": bundle["snapshotTick"],
        },
        "measurementReference": (
            "numericEvidence in this finding; selectedPixelBlock/selectedTarget "
            "and linked "
            "receipts identify the observation"
        ),
        "setupGaps": setup_gaps,
        "expectationGaps": expectations[case],
        "acceptance": (
            "Only promote after the declared setup and scene-specific expectation are "
            "verified; an insufficient or empty sample cannot pass."
        ),
    }


def investigate(
    bundle,
    case,
    finding_id,
    compare=None,
    receipt=None,
    *,
    geography=None,
    expectations=None,
):
    """Record current observations separately from historical reproduction."""
    if not ID.fullmatch(finding_id):
        raise ValueError(
            "finding-id must contain 1..80 lowercase letters, digits and hyphens"
        )
    target_y = None
    analysis_case = "coast" if case == "terrain" else case
    if case == "monuments":
        evidence, gaps, candidate, starts = monument_analysis(bundle)
        layer, issue = "structure-starts", 6
    elif analysis_case == "coast":
        evidence, gaps, candidate, starts = coast_analysis(bundle)
        layer, issue = "ground-height/surface-water", 7
    else:
        evidence, gaps, candidate, target_y = cave_analysis(bundle)
        starts, layer, issue = [], "cave-slices/fluidIntervals", 7
    if analysis_case == "coast" and geography and geography.get("discontinuities"):
        lead = geography["discontinuities"][0]
        midpoint = (lead["runStart"] + lead["runEndExclusive"] - 1) // 2
        x, z = (
            (lead["boundary"] - 1, midpoint)
            if lead["axis"] == "x"
            else (midpoint, lead["boundary"] - 1)
        )
        if inside(bundle["bounds"], x, z):
            candidate = bundle["columns"][
                (z - bundle["bounds"]["minZ"]) * bundle["width"]
                + x
                - bundle["bounds"]["minX"]
            ]
            evidence["selectedGeographicDiscontinuity"] = lead
            evidence["cameraTargetPolicy"] = (
                "Midpoint beside the leading structure-masked discontinuity; clamped camera points back at this measured terrain target."
            )
    selected_view = evidence.get("preferredBoundaryView") or evidence.get(
        "fallbackAirView"
    )
    camera_eye = selected_view.get("cameraEye") if selected_view else None
    if case == "terrain":
        gaps = [gap for gap in gaps if not gap.startswith("Historical")]
    finding = {
        "schemaVersion": 2,
        "findingId": finding_id,
        "createdAt": datetime.now(timezone.utc).isoformat(),
        "runId": bundle["manifest"]["runId"],
        "scenarioId": bundle["manifest"]["scenarioId"],
        "issue": None if case == "terrain" else issue,
        "issueUrl": None
        if case == "terrain"
        else f"https://github.com/intplex/terrarium-expanded/issues/{issue}",
        "case": case,
        "status": "incomplete",
        "reasonCode": (
            "insufficient-sample"
            if case == "monuments" and len(starts) < 2
            else "unverified-issue-expectation"
        ),
        "failureCategory": "configuration",
        "analysisCompleted": True,
        "reproductionStatus": "not_requested"
        if case == "terrain"
        else "issue-inspired",
        "layer": layer,
        "blockBounds": bundle["bounds"],
        "pixelBounds": {
            "minU": 0,
            "minV": 0,
            "maxUExclusive": bundle["width"],
            "maxVExclusive": bundle["depth"],
        },
        "coordinateContract": (
            "pixel(u,v)=(minX+u,minZ+v); east right; south down; north up"
        ),
        "selectedPixelBlock": point(candidate, bundle["bounds"]) if candidate else None,
        "selectedTarget": (
            {
                "x": candidate["x"] + 0.5,
                "y": target_y,
                "z": candidate["z"] + 0.5,
                "meaning": (
                    "measured target cell center; request position is camera "
                    "player feet, "
                    "selectedCameraEye is a separate measured air-eye pose when "
                    "available"
                ),
            }
            if candidate and target_y is not None
            else None
        ),
        "selectedCameraEye": camera_eye,
        "observedSymptom": measured_summary(analysis_case, evidence),
        "candidateRegression": candidate_regression(bundle, analysis_case),
        "numericEvidence": evidence,
        "confidence": (
            "high for validated raw column counts and coordinates; derived "
            "adjacency/source"
            " comparisons are inspection leads; historical reproduction and defect "
            "attribution are unestablished"
        ),
        "limitations": gaps,
        "nextRequestedView": request_for(
            bundle, finding_id, candidate, target_y, camera_eye
        ),
        "inputEvidence": [],
        "overlay": f"reviews/{finding_id}.svg",
    }
    metadata = tuple(
        metadata_path(bundle["root"], name).relative_to(bundle["root"]).as_posix()
        for name in ("manifest.json", "results.json")
    )
    for relative in metadata + (
        "scenario.json",
        "data/columns.json.gz",
        "data/structures.json",
        "data/source-samples.json.gz",
        "data/investigation-inputs.json",
        "configuration/vanilla-monument.json",
        "configuration/resolved-earth-preset.json",
    ):
        path = bundle["root"] / relative
        if path.is_file():
            finding["inputEvidence"].append({"path": relative, "sha256": sha256(path)})
    if compare:
        finding["comparison"] = compare_bundles(bundle, compare)
    if receipt:
        finding["supportingCapture"] = link_receipt(
            bundle, receipt, finding["nextRequestedView"]
        )
    if selected_view and finding["nextRequestedView"]:
        finding["nextRequestedView"]["reason"] += "; " + selected_view["linePolicy"]
    if geography is not None:
        finding["geography"] = geography
    if case == "terrain":
        finding["candidateRegression"] = {
            "status": "not_requested",
            "explanation": "General measurements are independent of historical issue acceptance. Declared checks are evaluated separately.",
        }
    explain_finding(bundle, finding, expectations)
    finding["availableMetrics"] = metric_values(finding)
    return finding, overlay_svg(bundle, starts, candidate)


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


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True, type=Path)
    parser.add_argument(
        "--case", default="terrain", choices=("terrain", "monuments", "coast", "cave")
    )
    parser.add_argument("--finding-id", required=True)
    parser.add_argument("--compare-run", type=Path)
    parser.add_argument("--receipt", type=Path)
    parser.add_argument("--geography", action="store_true")
    parser.add_argument("--shoreline", type=Path)
    parser.add_argument("--shoreline-buffer-meters", type=float)
    parser.add_argument("--min-step", type=int)
    parser.add_argument("--min-run", type=int)
    parser.add_argument("--expectations", type=Path)
    parser.add_argument(
        "--require-conclusion",
        action="store_true",
        help="Require declared checks: 0 passed, 2 unresolved, 3 failed",
    )
    args = parser.parse_args(argv)
    started = time.monotonic()
    try:
        if not args.geography and any(
            value is not None
            for value in (
                args.shoreline,
                args.shoreline_buffer_meters,
                args.min_step,
                args.min_run,
            )
        ):
            raise ValueError("Shoreline and geographic thresholds require --geography")
        bundle = load_bundle(args.run)
        other = load_bundle(args.compare_run) if args.compare_run else None
        geographic, geographic_svg = None, None
        if args.geography:
            from geography import analyze_geography, geography_svg as render_geography

            geographic = analyze_geography(
                bundle,
                shoreline=args.shoreline,
                shoreline_buffer_meters=args.shoreline_buffer_meters
                if args.shoreline_buffer_meters is not None
                else 1000.0,
                min_step=args.min_step if args.min_step is not None else 4,
                min_run=args.min_run if args.min_run is not None else 32,
            )
            geographic_svg = render_geography(bundle, geographic)
        expectations = read_json(args.expectations) if args.expectations else None
        finding, svg = investigate(
            bundle,
            args.case,
            args.finding_id,
            other,
            args.receipt,
            geography=geographic,
            expectations=expectations,
        )
        for option, path in (
            ("expectations", args.expectations),
            ("shoreline", args.shoreline),
        ):
            if path:
                finding["inputEvidence"].append(
                    {
                        "role": option,
                        "path": str(path.resolve()),
                        "sha256": sha256(path),
                    }
                )
        if expectations is not None:
            finding["expectationEvaluation"]["definition"] = expectations
        finding["analysisDurationMillis"] = round((time.monotonic() - started) * 1000)
        publish(bundle, finding, svg, geographic_svg)
        print(
            json.dumps(
                {
                    "finding": f"reviews/{args.finding_id}.json",
                    "status": finding["status"],
                    "reasonCode": finding["reasonCode"],
                    "analysisCompleted": True,
                    "report": f"reviews/{args.finding_id}.html",
                    "components": [
                        row
                        for row in finding["components"]
                        if row["status"]
                        in ("failed", "incomplete", "unavailable", "unsuitable")
                    ],
                }
            )
        )
        if args.require_conclusion:
            return {"passed": 0, "failed": 3}.get(finding["status"], 2)
        return 0
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"visualtest analyze: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
