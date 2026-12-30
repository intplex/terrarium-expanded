"""Measure coast discontinuities and actual monument starts."""

from collections import Counter

from .bundle import _forward_neighbors, inside, point, read_json


def monument_analysis(bundle):
    """Count actual scored starts and describe edge-censored neighbor distances."""
    b, columns = bundle["bounds"], bundle["columns"]
    structures = read_json(bundle["root"] / "data/structures.json")
    from visualtest.verification.structures import nearest_neighbors, unique_starts

    starts = unique_starts(
        [s for s in structures["starts"] if s["id"] == "minecraft:monument"]
    )
    unique = {(s["startChunkX"], s["startChunkZ"]): s for s in starts}
    scored = [
        s for s in starts if inside(b, s["startChunkX"] * 16, s["startChunkZ"] * 16)
    ]
    footprint = structures.get("surveyedFootprint") or bundle.get("manifest", {}).get(
        "region", {}
    ).get("halo")
    nearest = nearest_neighbors(starts, b, footprint)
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
