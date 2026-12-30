"""Freeze a bounded real-world verification request from verified preview inputs.

This module only reads retained evidence. It never resolves an original relative
preset path, downloads source data, changes the parent or creates a world."""

from __future__ import annotations

from copy import deepcopy
from pathlib import PurePosixPath

from visualtest.previews.bundle import read_json, verify_reference

from .input_profiles import (
    _effective_preset,
    _encoded,
    _pack_order,
    _profiles,
    _resource_identity,
)
from .policy import MINECRAFT_VERSION


def audit_profiles(parent, index, tiles, settings, project, retain):
    """Verify profile equality, source inventories and retained runtime inputs."""
    profiles = _profiles(parent, index)
    primary = None
    hashes, runtime_inputs, runtime_versions = [], [], {}
    generation_inventories = []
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
            inventory.get("minecraftVersion") != MINECRAFT_VERSION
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
    return primary, hashes, runtime_inputs, runtime_versions, generation_inventories
