"""Freeze a bounded real-world verification request from verified preview inputs.

This module only reads retained evidence. It never resolves an original relative
preset path, downloads source data, changes the parent or creates a world.
"""

from __future__ import annotations

from copy import deepcopy
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
from typing import Any

from preview_bundle import (
    SHA256,
    block_bounds,
    digest,
    integer,
    read_json,
    read_preview,
    read_regional_preview,
    verify_reference,
)

PROFILE_FIELDS = (
    "zoom",
    "sea_level",
    "ocean_floor_y",
    "below_sea_height_mode",
    "above_sea_height_mode",
    "terrain_base_url",
    "biomes_base_url",
    "surface_water_base_url",
    "coastline_base_url",
    "terrain_fixes",
    "world_border",
    "spawn_latitude",
    "spawn_longitude",
    "generation",
    "inland_water",
)
DIMENSION_RESOURCE = "/data/minecraft/dimension_type/overworld.json"
NOISE_RESOURCE = "/data/terrarium_expanded/worldgen/noise_settings/earth_overworld.json"


def _encoded(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def pack_tree_digest(root: Path) -> str:
    """The exact sorted-path/byte-digest policy of ScenarioDefinition.hashTree."""
    root = Path(root).absolute()
    if root.resolve(strict=True) != root or not root.is_dir():
        raise ValueError(f"Required datapack is missing or redirected: {root}")
    result = hashlib.sha256()
    paths = sorted(root.rglob("*"), key=lambda p: p.relative_to(root).as_posix())
    for path in paths:
        if path.resolve(strict=True) != path.absolute():
            raise ValueError(f"Datapack contains a redirected path: {path}")
        if path.is_file():
            result.update(path.relative_to(root).as_posix().encode("utf-8"))
            result.update(b"\0")
            result.update(digest(path).encode("ascii"))
            result.update(b"\n")
    return result.hexdigest()


def _profiles(root, index):
    if index["kind"] == "preview":
        return [(root, index["inputs"])]
    profiles = []
    for tile in index["tiles"]:
        result_path = verify_reference(root, tile["workerResult"])
        profiles.append((result_path.parent, read_json(result_path)["inputs"]))
    return profiles


def _assert_explicit_matches(actual, expected, path):
    """Omitted preset defaults are permitted only with retained effective values."""
    if isinstance(actual, dict) and isinstance(expected, dict):
        for key, value in actual.items():
            if key not in expected:
                raise ValueError(f"Unsupported retained preset setting {path}.{key}")
            _assert_explicit_matches(value, expected[key], path + "." + key)
    elif _encoded(actual) != _encoded(expected):
        raise ValueError(f"Retained preset and effective setting differ at {path}")


def _effective_preset(preset, settings):
    derived = deepcopy(preset)
    try:
        overworld = derived["dimensions"]["minecraft:overworld"]
        generator = overworld["generator"]
        source = generator["biome_source"]
    except (KeyError, TypeError) as error:
        raise ValueError("Retained preset has no Earth overworld profile") from error
    if (
        overworld.get("type") != "minecraft:overworld"
        or generator.get("type") != "minecraft:noise"
        or generator.get("settings") != "terrarium_expanded:earth_overworld"
        or not isinstance(source, dict)
        or source.get("type") != "terrarium_expanded:ecoregion_tiles"
    ):
        raise ValueError("Unsupported retained Earth generator or dimension")
    expected = {key: deepcopy(settings[key]) for key in PROFILE_FIELDS}
    expected.update(
        type="terrarium_expanded:ecoregion_tiles",
        max_mountain_y=settings["requested_max_mountain_y"],
        biome_integration=settings["requested_biome_integration"],
    )
    _assert_explicit_matches(source, expected, "biome_source")
    # A derived presetFile cannot request bundled-only automatic integration.
    # Keep the effective vanilla decision explicit and audit this setup change.
    expected["biome_integration"] = settings["biome_integration"]
    generator["biome_source"] = expected
    return derived


def _pack_order(scenario, inventory, preset_sha256, project):
    packs = inventory.get("packOrder")
    if not isinstance(packs, list):
        raise ValueError("Verification requires the retained ordered pack inventory")
    if scenario.get("additionalDatapacks") != []:
        raise ValueError(
            "Verification does not support missing or additional preview packs"
        )
    if scenario.get("settings", {}).get("worldPreset") != "terrarium_expanded:earth":
        raise ValueError(
            "Verification requires the original Earth world-preset selection"
        )
    if len(packs) > 1:
        raise ValueError("Verification does not support additional preview packs")
    if not packs:
        if scenario.get("settings", {}).get("base") != "bundled":
            raise ValueError("Only a bundled preview may have an empty pack order")
        if scenario.get("datapackOrder", []) != []:
            raise ValueError("Original scenario and retained pack priority differ")
        return []
    pack = packs[0]
    if (
        not isinstance(pack, dict)
        or pack.get("id") != "server-earth"
        or pack.get("origin") not in ("starter", "player-preset")
        or not SHA256.fullmatch(str(pack.get("sha256", "")))
    ):
        raise ValueError("Unsupported or incomplete retained pack identity")
    if scenario.get("datapackOrder", ["server-earth"]) != ["server-earth"]:
        raise ValueError("Original scenario and retained pack priority differ")
    expected = (
        pack_tree_digest(project / "datapacks/server-earth")
        if pack["origin"] == "starter"
        else preset_sha256
    )
    if pack["sha256"] != expected:
        raise ValueError("Required original pack bytes are unavailable or changed")
    return deepcopy(packs)


def _resource_identity(root, inventory, settings):
    resources = {}
    for reference in inventory["resources"]:
        path = verify_reference(root, reference)
        name = reference.get("resource")
        if not isinstance(name, str) or name in resources:
            raise ValueError("Missing or duplicate retained registry resource identity")
        resources[name] = (reference["sha256"], path)
    if not {DIMENSION_RESOURCE, NOISE_RESOURCE} <= resources.keys():
        raise ValueError(
            "Verification requires retained dimension and noise resource bytes"
        )
    dimension = read_json(resources[DIMENSION_RESOURCE][1])
    noise = read_json(resources[NOISE_RESOURCE][1])
    if (
        dimension.get("min_y") != settings["min_y"]
        or dimension.get("height") != settings["height"]
        or dimension.get("logical_height") != settings["height"]
        or noise.get("noise", {}).get("min_y") != settings["min_y"]
        or noise.get("noise", {}).get("height") != settings["height"]
        or noise.get("default_block", {}).get("Name") != "minecraft:stone"
        or noise.get("default_fluid", {}).get("Name") != "minecraft:water"
    ):
        raise ValueError(
            "Retained dimension/noise bytes differ from the supported effective profile"
        )
    if "dimension" in settings and _encoded(settings["dimension"]) != _encoded(
        dimension
    ):
        raise ValueError("Retained effective dimension differs from its resource bytes")
    if "noise_range" in settings and _encoded(settings["noise_range"]) != _encoded(
        noise["noise"]
    ):
        raise ValueError(
            "Retained effective noise range differs from its resource bytes"
        )
    return {name: value[0] for name, value in sorted(resources.items())}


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
    profiles = _profiles(parent, index)
    primary = None
    hashes, runtime_inputs, runtime_versions = [], [], {}
    generation_inventories = []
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
    for position, (root, inputs) in enumerate(profiles):
        paths = {
            name: verify_reference(root, reference)
            for name, reference in inputs.items()
        }
        scenario = read_json(paths["scenario"])
        preset = read_json(paths["preset"])
        inventory = read_json(paths["inventory"])
        for path in paths.values():
            retain(path)
        for reference in inventory["resources"]:
            retain(verify_reference(root, reference))
        if (
            scenario.get("serverProperties", {}).get("generate-structures")
            is not settings["generate_structures"]
        ):
            raise ValueError("Original and effective structure settings differ")
        if (
            inventory.get("minecraftVersion") != "1.21.11"
            or inventory.get("effectiveIntegration") != "vanilla"
            or inventory.get("requestedIntegration")
            != settings["requested_biome_integration"]
        ):
            raise ValueError("Unsupported or missing retained runtime profile")
        if _encoded(tiles[position].settings) != _encoded(settings):
            raise ValueError("Parent contains different effective settings")
        derived_preset = _effective_preset(preset, settings)
        packs = _pack_order(scenario, inventory, inputs["preset"]["sha256"], project)
        resources = _resource_identity(root, inventory, settings)
        identity = {"preset": derived_preset, "packs": packs, "resources": resources}
        if primary is not None and _encoded(identity) != _encoded(primary["identity"]):
            raise ValueError("Parent contains incompatible retained inputs")
        if primary is None:
            primary = dict(identity=identity, scenario=scenario, inventory=inventory)
        hashes.append(
            dict(
                root=root.relative_to(parent).as_posix(),
                inputs=deepcopy(inputs),
                packs=packs,
                resources=resources,
            )
        )
        for reference in inventory["retainedRuntimeInputs"]:
            source = verify_reference(root, reference)
            parts = PurePosixPath(reference["path"]).parts
            if (
                len(parts) < 2
                or parts[0] != "runtime-data"
                or parts[1] not in ("cache", "config")
            ):
                raise ValueError("Unsupported retained runtime input path")
            relative = PurePosixPath(*parts[1:]).as_posix()
            previous = runtime_versions.get(relative)
            if previous is not None and previous != reference["sha256"]:
                raise ValueError("Parent retains mixed runtime input byte versions")
            if previous is None:
                runtime_versions[relative] = reference["sha256"]
                runtime_inputs.append(
                    dict(source=source, path=relative, sha256=reference["sha256"])
                )
            if parts[1] == "config":
                retain(source)
        tile_quality = tiles[position].quality
        if tile_quality:
            quality_path = verify_reference(
                root, tiles[position].receipt["sourceQuality"]
            )
            retain(quality_path)
            quality = read_json(quality_path)
            for reference in quality.get("inventory", {}).values():
                retain(verify_reference(root, reference))
            if isinstance(quality.get("provenance"), dict):
                retain(verify_reference(root, quality["provenance"]))
            generation_inventories.append(
                deepcopy(tile_quality["generationInventory"]["inventory"])
            )
    if primary is None:
        raise ValueError("Preview has no retained input profiles to verify")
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
