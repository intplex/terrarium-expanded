"""Analyze retained world bundles for ``visualtest analyze``.

No terrain is changed, no image baseline is approved, and an incomplete investigation
never becomes a passing regression. This private backend uses only the Python
standard library; use ``python scripts/visualtest/cli.py analyze`` for discovery
and normal command-line use."""

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from visualtest.analysis.investigation.bundle import (
    ID,
    inside,
    load_bundle,
    metadata_path,
    point,
    read_json,
    sha256,
)
from visualtest.analysis.investigation.capture import link_receipt, request_for
from visualtest.analysis.investigation.caves import cave_analysis
from visualtest.analysis.investigation.comparison import compare_bundles
from visualtest.analysis.investigation.presentation import (
    measured_summary,
    overlay_svg,
    publish,
)
from visualtest.analysis.investigation.regression import candidate_regression
from visualtest.analysis.investigation.surface import coast_analysis, monument_analysis
from visualtest.analysis.outcomes import explain_finding, metric_values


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
            from visualtest.analysis.geographic.rendering import (
                geography_svg as render_geography,
            )
            from visualtest.analysis.geography import analyze_geography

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
