"""Audit exact preview joins and cross-phase water input attribution."""

from __future__ import annotations

from .policy import MODEL_FIELDS, REFERENCE_POLICY


def _preview_samples(source, bounds, prepared):
    if source is None:
        return {}
    from visualtest.analysis.inspection import load_source

    reader = load_source(source, block_bounds=bounds)
    if prepared and reader.index_sha256 != prepared["parent"]["indexSha256"]:
        raise ValueError("Original preview index changed before water join")
    grid, samples = reader.grid, {}
    b, spacing = grid["blockBounds"], grid["blocksPerPixel"]
    names = [key for key in MODEL_FIELDS if key in reader.fields]
    for row in range(
        max(0, (bounds["minZ"] - b["minZ"]) // spacing),
        min(
            grid["height"],
            (bounds["maxZExclusive"] - b["minZ"] + spacing - 1) // spacing,
        ),
    ):
        for col in range(
            max(0, (bounds["minX"] - b["minX"]) // spacing),
            min(
                grid["width"],
                (bounds["maxXExclusive"] - b["minX"] + spacing - 1) // spacing,
            ),
        ):
            sample = reader.cell(col, row, names)
            x, z = sample["sampled"]["x"], sample["sampled"]["z"]
            if (
                bounds["minX"] <= x < bounds["maxXExclusive"]
                and bounds["minZ"] <= z < bounds["maxZExclusive"]
                and sample["status"] != "missing"
            ):
                samples[x, z] = sample
    return samples


def _source_map(inventory):
    from visualtest.verification.aquifer.identity import _source_identity

    # Cached model reads can consume no new decoder bytes.
    if (
        isinstance(inventory, dict)
        and type(inventory.get("schemaVersion")) is int
        and inventory.get("schemaVersion") == 1
        and inventory.get("recordCount") == 0
        and inventory.get("records") == []
        and inventory.get("changedKeys") == 0
        and inventory.get("missingKeys") == 0
        and inventory.get("kind") == "source-input-inventory"
        and inventory.get("scope") == "conservative-batch"
        and inventory.get("identityPolicy") == "sha256-of-exact-decoder-input-bytes-v1"
    ):
        return {}
    return dict(_source_identity(inventory))


def attribution(evidence, generation, model, prepared, analysis):
    checks = []

    def check(name, status, reason=None):
        item = dict(field=name, status=status)
        if reason:
            item["reason"] = reason
        checks.append(item)

    check(
        "referencePolicy",
        "matched"
        if evidence.get("sourceReferencePolicyVersion") == REFERENCE_POLICY
        else "unresolved",
    )
    check(
        "candidatePolicy",
        "matched"
        if evidence.get("candidatePolicy") == "mapped-water-band-v1"
        else "unresolved",
    )
    check(
        "modelReferencePhase",
        "matched"
        if evidence.get("modelReferencePhase") == "water-placement-model-reference-v1"
        else "unresolved",
    )
    expected_clock = dict(tick=evidence.get("tick"), gameTime=evidence.get("gameTime"))
    check(
        "modelReferenceClock",
        "matched"
        if evidence.get("modelReferenceClock") == expected_clock
        else "unresolved",
    )
    check(
        "profile",
        "matched"
        if evidence.get("profileMatchesRetained") is True
        and isinstance(evidence.get("profile"), dict)
        and evidence["profile"] == evidence.get("requestedProfile")
        else "unresolved",
    )
    check(
        "generationVersion",
        "unresolved" if evidence.get("generationVersion") is None else "recorded",
        evidence.get(
            "generationVersionPolicy", "No independent generation version was provided"
        ),
    )
    try:
        gen, after = _source_map(generation), _source_map(model)
        changed = [key for key in gen.keys() & after.keys() if gen[key] != after[key]]
        check(
            "generationToModelSources",
            "different"
            if changed
            else "matched"
            if gen.keys() & after.keys()
            else "unresolved",
            "Shared decoder input keys compared; model may add source reads, while cached reads add no records.",
        )
        originals = (
            prepared.get("sourceIdentity", {}).get("generationInventories", [])
            if prepared
            else []
        )
        if not originals:
            check(
                "previewSources",
                "unresolved",
                "Original preview has no stable source byte inventory",
            )
        else:
            previous = {}
            for inventory in originals:
                for key, value in _source_map(inventory).items():
                    if key in previous and previous[key] != value:
                        raise ValueError(
                            "Original preview has conflicting source versions"
                        )
                    previous[key] = value
            changed = any(
                gen[key] != value for key, value in previous.items() if key in gen
            )
            missing = any(key not in gen for key in previous)
            check(
                "previewSources",
                "different"
                if changed
                else "unresolved"
                if missing or not previous
                else "matched",
            )
    except (ValueError, KeyError, TypeError) as error:
        check("sourceIdentity", "unresolved", str(error))
    check(
        "previewModelValues",
        "different"
        if analysis["counts"]["changedPreviewSamples"]
        else "matched"
        if analysis["counts"]["comparablePreviewSamples"]
        else "unresolved",
    )
    return dict(
        status="unresolved"
        if any(item["status"] in ("unresolved", "different") for item in checks)
        else "matched",
        comparisons=checks,
        limitation="Identity checks describe conservative source batches; no original generation-time block trace is available.",
    )
