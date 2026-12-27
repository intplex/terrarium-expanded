"""Verified input profiles operations for verification inputs."""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from pathlib import Path

from visualtest.previews.bundle import SHA256, digest, read_json, verify_reference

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
