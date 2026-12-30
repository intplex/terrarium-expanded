"""Describe the retained setup needed for a scene-specific regression."""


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
