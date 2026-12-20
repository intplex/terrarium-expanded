"""Explain observations independently of pipeline and historical issue outcomes."""

from __future__ import annotations

import json
import math
import re
import gzip


def optional_record(root, name):
    path = root / name
    if not path.is_file():
        return None
    with path.open(encoding="utf-8-sig") as stream:
        record = json.load(stream)
    if not isinstance(record, dict):
        raise ValueError(f"Expected a JSON object: {name}")
    return record


def component(identifier, label, status, explanation, evidence=None):
    return {
        "id": identifier,
        "label": label,
        "status": status,
        "explanation": explanation,
        "evidence": evidence or [],
    }


def pipeline_components(bundle):
    """Read final producer outcomes, never infer them from successful images."""
    root, run_id = bundle["root"], bundle["manifest"]["runId"]
    results = optional_record(root, "results.json")
    launcher = optional_record(root, "launch-status.json")
    rows = []
    for record, identity, filename, label in (
        (results, "runId", "results.json", "World pipeline"),
        (launcher, "run_id", "launch-status.json", "Owning process"),
    ):
        if record and record.get(identity) != run_id:
            raise ValueError(f"Run identity differs in {filename}")
        status = record.get("status", "unknown") if record else "unknown"
        reason = (
            f"Recorded producer status: {status}. This is separate from terrain checks."
            if record
            else "No producer outcome is recorded yet."
        )
        if record and record.get("failureCategory"):
            reason += f" Failure category: {record['failureCategory']}."
        rows.append(component(filename[:-5], label, status, reason, [filename]))
    if results:
        for stage in results.get("stages", []):
            if not isinstance(stage, dict):
                continue
            name = stage.get("id", stage.get("stage", stage.get("name", "stage")))
            explanation = (
                stage.get("message")
                or stage.get("reason")
                or stage.get("completionEvidence")
            )
            if not isinstance(explanation, str):
                explanation = (
                    f"The {name} stage recorded {stage.get('status', 'unknown')}."
                )
            rows.append(
                component(
                    "stage:" + str(name),
                    str(name).replace("-", " ").capitalize(),
                    stage.get("status", "unknown"),
                    explanation,
                    ["results.json"],
                )
            )
        for assertion in results.get("assertions", []):
            if not isinstance(assertion, dict):
                continue
            status = assertion.get("status", assertion.get("result", "unknown"))
            identifier = str(assertion.get("id", "assertion"))
            explanation = f"Check {identifier}: {status}."
            expected = assertion.get("expected")
            if isinstance(expected, (str, int, float, bool)):
                explanation += f" Expected {expected}."
            observed = assertion.get("observed")
            if isinstance(observed, (str, int, float, bool)):
                explanation += f" Observed {observed}."
            rows.append(
                component(
                    "assertion:" + identifier,
                    identifier.replace("-", " "),
                    status,
                    explanation,
                    ["results.json"],
                )
            )
    return rows


def metric_values(finding):
    """An explicit allowlist prevents expression evaluation and misspelled checks."""
    evidence = finding["numericEvidence"]
    metrics = {}
    if finding["case"] in ("coast", "terrain"):
        histogram = evidence["groundStepHistogram"]
        metrics["coast.maximumGroundStep"] = max(map(int, histogram), default=None)
        metrics["coast.selectedWaterColumns"] = evidence["selectedWaterColumns"]
    elif finding["case"] == "monuments":
        metrics["monuments.count"] = evidence["uniqueMonumentStartsInsideScoredBounds"]
        metrics["monuments.eligibleColumns"] = evidence["sampledEligibleOceanColumns"]
    geography = finding.get("geography")
    if geography:
        geographic_metrics = dict(geography["metrics"])
        # Preserve descriptive zero counts, but absence needs a measured
        # population before it can satisfy a terrain check.
        if not geographic_metrics.get("measuredGroundPairs"):
            for key in (
                "groundStepAtLeastThresholdPairs",
                "maximumGroundStep",
                "longDiscontinuityRuns",
                "longestDiscontinuityBlocks",
            ):
                geographic_metrics[key] = None
        if not geographic_metrics.get("unmaskedGroundColumns"):
            for key in (
                "mappedSeaLevelPlateauColumns",
                "mappedSeaLevelPlateauDryColumns",
            ):
                geographic_metrics[key] = None
        if not geographic_metrics.get("mappedSeaLevelPlateauColumns"):
            geographic_metrics["mappedSeaLevelPlateauDryColumns"] = None
        if not geographic_metrics.get("referenceOffshoreColumns"):
            geographic_metrics["dryOffshoreColumns"] = None
            geographic_metrics["dryOffshoreFraction"] = None
        classes = geography.get("shorelineClasses")
        if classes is not None and not any(
            kind in ("offshore", "land", "reference-water-hole") for kind in classes
        ):
            geographic_metrics["referenceOffshoreColumns"] = None
        metrics.update(
            {"geography." + key: value for key, value in geographic_metrics.items()}
        )
    comparison = finding.get("comparison")
    for key in (
        "groundY",
        "waterTopY",
        "waterFloorY",
        "surfaceWater",
        "biomeId",
        "fluidIntervals",
    ):
        metrics["comparison.changedColumns." + key] = (
            comparison["differentColumns"].get(key)
            if comparison and comparison["status"] == "passed"
            else None
        )
    return metrics


def evaluate_expectations(document, finding=None, *, metrics=None):
    """Evaluate declared inclusive bounds without approving an image baseline."""
    if not isinstance(document, dict) or set(document) - {
        "schemaVersion",
        "description",
        "checks",
    }:
        raise ValueError(
            "Expectations require schemaVersion, description and checks only"
        )
    if (
        type(document.get("schemaVersion")) is not int
        or document["schemaVersion"] != 1
        or not isinstance(document.get("description"), str)
        or not document["description"].strip()
    ):
        raise ValueError("Expectations need schemaVersion 1 and a nonblank description")
    checks = document.get("checks")
    if not isinstance(checks, list) or not 1 <= len(checks) <= 64:
        raise ValueError("Expectations need 1..64 checks")
    registry = metrics
    metrics = (
        metric_values(finding)
        if registry is None
        else {name: detail["value"] for name, detail in registry.items()}
    )
    evaluated, ids = [], set()
    for check in checks:
        if not isinstance(check, dict) or set(check) - (
            {
                "id",
                "metric",
                "min",
                "max",
                "explanation",
            }
            | ({"units", "minSamples"} if registry is not None else set())
        ):
            raise ValueError("Unknown expectation fields")
        identifier = check.get("id")
        if (
            not isinstance(identifier, str)
            or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,79}", identifier)
            or identifier in ids
        ):
            raise ValueError(
                "Expectation IDs must be unique, lowercase safe identifiers"
            )
        ids.add(identifier)
        name = check.get("metric")
        if not isinstance(name, str) or name not in metrics:
            raise ValueError(
                f"Unknown or disabled metric: {name}; enable its diagnostic flag"
            )
        if (
            not isinstance(check.get("explanation"), str)
            or not check["explanation"].strip()
        ):
            raise ValueError(f"Check {identifier} needs a plain-language explanation")
        limits = {key: check[key] for key in ("min", "max") if key in check}
        if not limits or any(
            isinstance(v, bool)
            or not isinstance(v, (int, float))
            or not math.isfinite(v)
            for v in limits.values()
        ):
            raise ValueError(f"Check {identifier} needs finite numeric min/max bounds")
        if limits.get("min", -math.inf) > limits.get("max", math.inf):
            raise ValueError(f"Check {identifier} has min above max")
        value = metrics[name]
        support = None
        if registry is not None:
            detail = registry[name]
            if check.get("units", detail["units"]) != detail["units"]:
                raise ValueError(f"Check {identifier} units differ from metric {name}")
            minimum = check.get("minSamples", 1)
            if type(minimum) is not int or not 1 <= minimum <= 16777216:
                raise ValueError(f"Check {identifier} minSamples must be 1..16777216")
            support = detail["supportSamples"]
            supported = support >= minimum and detail.get("supported", True)
        else:
            supported = True
        if value is None or not supported:
            status, reason = (
                "unavailable",
                "Required measurements, sample support or a comparable control are unavailable.",
            )
        elif (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
        ):
            raise ValueError(f"Metric {name} is not a finite numeric measurement")
        else:
            passed = (
                limits.get("min", -math.inf) <= value <= limits.get("max", math.inf)
            )
            status = "passed" if passed else "failed"
            reason = (
                f"Measured {value}; required "
                + ", ".join(f"{k}={v}" for k, v in limits.items())
                + "."
            )
        evaluated.append(
            {
                **check,
                "observed": value,
                "status": status,
                "reason": reason,
                **({"supportSamples": support} if registry is not None else {}),
            }
        )
    status = (
        "failed"
        if any(c["status"] == "failed" for c in evaluated)
        else "incomplete"
        if any(c["status"] == "unavailable" for c in evaluated)
        else "passed"
    )
    return {
        "status": status,
        "description": document["description"],
        "checks": evaluated,
    }


def conclusion_exit_code(evaluation, require_conclusion=False):
    """Shared observation/check exit policy; producer outcomes remain separate."""
    if not require_conclusion:
        return 0
    if evaluation["status"] == "failed":
        return 3
    if evaluation["status"] != "passed":
        return 2
    return 0


def explain_finding(bundle, finding, expectations=None):
    """A missing historical recipe must not erase a fully measured current case."""
    rows = pipeline_components(bundle)
    rows.append(
        component(
            "measurements",
            "Measured terrain",
            "complete",
            finding["observedSymptom"],
            ["data/columns.json.gz"],
        )
    )
    geography = finding.get("geography")
    rows.append(
        component(
            "geography",
            "Geographic diagnostics",
            "complete" if geography else "not_requested",
            geography["summary"]
            if geography
            else "Enable --geography for structure-masked steps, plateaus and transects.",
        )
    )
    if geography:
        for key, label in (
            ("structureExclusion", "Structure masking"),
            ("seaLevelPlateau", "Mapped sea-level plateau"),
            ("shoreline", "Independent shoreline"),
        ):
            detail = geography[key]
            rows.append(
                component(
                    key,
                    label,
                    detail["status"],
                    detail.get("explanation", "See geographic measurements."),
                )
            )
    provenance = optional_record(bundle["root"], "data/investigation-inputs.json")
    provenance_path = bundle["root"] / "data/source-provenance.json.gz"
    if provenance_path.is_file():
        with gzip.open(provenance_path, "rt", encoding="utf-8") as stream:
            replay = json.load(stream)
        replay_status = replay.get("status", "unknown")
        rows.append(
            component(
                "provenance",
                "Source decision evidence",
                replay_status,
                f"Production sampling replay: {replay.get('completedSamples', '?')} completed, "
                f"{replay.get('failedSamples', '?')} failed samples. This does not certify original generation-time decisions.",
                ["data/source-provenance.json.gz"],
            )
        )
    else:
        rows.append(
            component(
                "provenance",
                "Source decision evidence",
                "not_requested",
                "Optional source replay is absent. Use run --source-provenance when source decisions matter.",
            )
        )
    comparison = finding.get("comparison")
    rows.append(
        component(
            "comparison",
            "Matched control",
            comparison["status"] if comparison else "not_requested",
            "; ".join(comparison["reasons"])
            if comparison and comparison["reasons"]
            else "Input identity was checked; individual changed-column counts remain separate."
            if comparison
            else "No comparison run supplied.",
        )
    )
    rows.append(
        component(
            "capture",
            "Target screenshot",
            "linked" if finding.get("supportingCapture") else "not_linked",
            "A verified screenshot matches the finding's measured target and requested pose."
            if finding.get("supportingCapture")
            else "No matching screenshot is linked. Other run images are context only.",
        )
    )
    if finding["case"] == "cave":
        toggles = (provenance or {}).get("worldgenToggles", {})
        disabled = toggles.get("caves") is False
        rows.append(
            component(
                "cave_scope",
                "Cave reproduction scope",
                "unsuitable" if disabled else "limited",
                "Caves are disabled in this scene; it cannot reproduce a cave-generation defect."
                if disabled
                else "Water-cell adjacency does not establish a complete hydraulic passage.",
            )
        )
    checks = (
        evaluate_expectations(expectations, finding)
        if expectations is not None
        else {
            "status": "not_requested",
            "checks": [],
            "description": "No terrain acceptance checks supplied. Measurements do not imply terrain correctness.",
        }
    )
    finding["expectationEvaluation"] = checks
    rows.append(
        component(
            "expectations",
            "Declared terrain checks",
            checks["status"],
            checks["description"],
        )
    )
    for check in checks["checks"]:
        rows.append(
            component(
                "check:" + check["id"],
                check["id"],
                check["status"],
                check["explanation"] + " " + check["reason"],
            )
        )
    rows.extend(
        [
            component(
                "cause",
                "Cause verification",
                "not_established",
                "Measurements and source correlations are retained; no causal intervention was evaluated.",
            ),
            component(
                "historical",
                "Historical reproduction",
                "not_requested" if finding["case"] == "terrain" else "unknown",
                "This is a general terrain investigation; no historical reproduction was requested."
                if finding["case"] == "terrain"
                else "The original issue recipe is not certified. This does not invalidate current-run observations.",
            ),
        ]
    )
    finding["components"] = rows
    finding["status"] = (
        "observed" if checks["status"] == "not_requested" else checks["status"]
    )
    finding["reasonCode"] = {
        "observed": "measurements-recorded",
        "passed": "declared-checks-passed",
        "failed": "declared-checks-failed",
        "incomplete": "required-measurements-unavailable",
    }[finding["status"]]
    finding["failureCategory"] = (
        "terrain-expectation" if checks["status"] == "failed" else None
    )
    return finding
