"""Assemble bounded cave observations and their interpretation limits."""

from collections import Counter

from .bundle import WATER, point, read_json, sha256
from .cave_geometry import (
    fluid_components,
    select_air_chamber,
    select_cave_boundary,
    select_section_boundary,
)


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
