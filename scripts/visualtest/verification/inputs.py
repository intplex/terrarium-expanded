"""Freeze a bounded real-world verification request from verified preview inputs.

This module only reads retained evidence. It never resolves an original relative
preset path, downloads source data, changes the parent or creates a world."""

from __future__ import annotations

import json
import re
from copy import deepcopy
from pathlib import Path
from typing import Any

from visualtest.previews.bundle import (
    block_bounds,
    digest,
    integer,
    read_json,
    read_preview,
    read_regional_preview,
    verify_reference,
)
from visualtest.verification.runtime.input_audit import audit_profiles
from visualtest.verification.runtime.input_profiles import pack_tree_digest


def prepare_verification_inputs(
    parent: Path,
    bounds: dict,
    *,
    halo_chunks: int = 2,
    project: Path,
) -> dict[str, Any]:
    """Validate all published receipts and return a derivation without writing.

    ``runtimeInputs`` contains verified source Paths for the caller to copy into
    its fresh owned runtime. Those files are later cache copies, not proof that
    mutable geographic services will reproduce the parent generation inputs.
    """
    bounds = block_bounds(bounds)
    integer(halo_chunks, "verification haloChunks", 0, 8)
    for value in bounds.values():
        integer(value, "verification world coordinate", -30_000_000, 30_000_000)
    parent = Path(parent).resolve(strict=True)
    if parent.is_file():
        if parent.name != "preview.json":
            raise ValueError("Verification parent entry point must be preview.json")
        parent = parent.parent
    project = Path(project).resolve(strict=True)
    setup_pack_sha256 = pack_tree_digest(project / "datapacks/server-earth")
    index_path = parent / "preview.json"
    frozen_index = digest(index_path)
    original_index = read_json(index_path)
    footprint = original_index.get("blockBounds", {})
    try:
        contained = all(
            footprint[f"min{axis}"] <= bounds[f"min{axis}"]
            and bounds[f"max{axis}Exclusive"] <= footprint[f"max{axis}Exclusive"]
            for axis in ("X", "Z")
        )
    except (KeyError, TypeError) as error:
        raise ValueError("Preview has no valid retained footprint") from error
    if not contained:
        raise ValueError("Verification selection must lie within the parent footprint")
    if original_index.get("kind") == "preview":
        index, tile = read_preview(parent)
        tiles = [tile]
    elif original_index.get("kind") == "preview-regional":
        index, tiles = read_regional_preview(parent)
    else:
        raise ValueError("Verification requires a published preview parent")
    if not tiles:
        raise ValueError("Preview has no retained effective settings to verify")
    settings = deepcopy(tiles[0].effective_settings())
    seed = settings.get("seed")
    if (
        not isinstance(seed, str)
        or not re.fullmatch(r"-?[0-9]+", seed)
        or not -(1 << 63) <= int(seed) < 1 << 63
        or seed != index.get("seed")
    ):
        raise ValueError("Verification requires the original signed decimal seed")
    retained = {}

    def retain(path):
        relative = path.relative_to(parent).as_posix()
        retained[relative] = dict(
            source=path, path="parent/" + relative, sha256=digest(path)
        )

    retain(index_path)
    plan_path = verify_reference(parent, index["plan"])
    retain(plan_path)
    plan = read_json(plan_path)
    if index["kind"] == "preview":
        retain(verify_reference(parent, plan["request"]))
        retain(verify_reference(parent, index["workerResult"]))
    else:
        retain(verify_reference(parent, plan["originalScenario"]))
        retain(verify_reference(parent, plan["scenario"]))
        for reference in plan["resources"]:
            retain(verify_reference(parent, reference))
        for tile_record in index["tiles"]:
            retain(verify_reference(parent, tile_record["request"]))
            retain(verify_reference(parent, tile_record["workerResult"]))
    primary, hashes, runtime_inputs, runtime_versions, generation_inventories = (
        audit_profiles(parent, index, tiles, settings, project, retain)
    )
    original = primary["scenario"]
    scenario = {
        "schemaVersion": 1,
        "id": "verification-primary",
        "seed": seed,
        "settings": {
            "worldPreset": "terrarium_expanded:earth",
            "presetFile": "resolved-preset.json",
        },
        "serverProperties": {"generate-structures": settings["generate_structures"]},
        "additionalDatapacks": [],
        "datapackOrder": ["server-earth"],
        "region": {
            "blockBounds": bounds,
            "haloChunks": halo_chunks,
            "requestOrder": "bounded-parallel",
            "concurrency": 4,
        },
        "data": {"mode": "online-cache"},
        "captures": [],
        "expectations": [],
    }
    if "deadlines" in original:
        scenario["deadlines"] = deepcopy(original["deadlines"])
    changes = [
        dict(
            field="region",
            before=deepcopy(original.get("region")),
            after=deepcopy(scenario["region"]),
        ),
        dict(field="captures", before=deepcopy(original.get("captures")), after=[]),
        dict(
            field="expectations",
            before=deepcopy(original.get("expectations")),
            after=deepcopy(scenario["expectations"]),
        ),
        dict(
            field="settings",
            before=deepcopy(original["settings"]),
            after=deepcopy(scenario["settings"]),
            reason="Materialize retained effective defaults and vanilla integration in an owned preset file",
        ),
        dict(
            field="datapackOrder",
            before=deepcopy(primary["identity"]["packs"]),
            after=["server-earth"],
            reason="Existing runner stages the retained preset in its server-earth setup pack",
        ),
    ]
    grid = index.get("globalGrid", index["grid"])
    spacing = grid["blocksPerPixel"]
    matched = observed = 0
    for tile in tiles:
        for (x, z), validity in zip(
            tile.sample_coordinates(),
            tile.planes["columnValid"].iter_values(),
            strict=True,
        ):
            if (
                bounds["minX"] <= x < bounds["maxXExclusive"]
                and bounds["minZ"] <= z < bounds["maxZExclusive"]
            ):
                observed += 1
                matched += validity == 1
    min_cx, min_cz = bounds["minX"] // 16, bounds["minZ"] // 16
    max_cx, max_cz = (
        (bounds["maxXExclusive"] - 1) // 16 + 1,
        (bounds["maxZExclusive"] - 1) // 16 + 1,
    )
    width, depth = max_cx - min_cx, max_cz - min_cz
    columns = (bounds["maxXExclusive"] - bounds["minX"]) * (
        bounds["maxZExclusive"] - bounds["minZ"]
    )
    if digest(index_path) != frozen_index:
        raise ValueError("Parent preview changed while deriving verification inputs")
    return {
        "parent": {
            "id": index["id"],
            "kind": index["kind"],
            "path": str(parent),
            "indexSha256": frozen_index,
        },
        "blockBounds": bounds,
        "haloChunks": halo_chunks,
        "settings": settings,
        "scenario": scenario,
        "preset": primary["identity"]["preset"],
        "presetBytes": (
            json.dumps(primary["identity"]["preset"], indent=2, allow_nan=False) + "\n"
        ).encode("utf-8"),
        "inputHashes": {
            "parentIndexSha256": frozen_index,
            "profiles": hashes,
            "retainedRuntimeInputs": runtime_versions,
            "setupPackSha256": setup_pack_sha256,
        },
        "changes": changes,
        "runtimeInputs": runtime_inputs,
        "retainedInputs": list(retained.values()),
        "sourceIdentity": {
            "scope": "conservative-batch",
            "generationInventories": generation_inventories,
            "reconstructsBytes": False,
            "limitation": "Observed decoder hashes and later retained cache copies cannot guarantee the same mutable source inputs in a fresh world; missing preview samples remain unmatched.",
        },
        "previewCoverage": {
            "blocksPerPixel": spacing,
            "observedSamples": observed,
            "matchedSamples": matched,
            "unmatchedColumns": columns - matched,
        },
        "cost": {
            "scoredColumns": columns,
            "interiorChunks": width * depth,
            "requestedChunks": (width + 2 * halo_chunks) * (depth + 2 * halo_chunks),
        },
    }
