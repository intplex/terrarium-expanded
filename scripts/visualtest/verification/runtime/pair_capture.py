"""Verified pair capture operations for verification aquifers."""

from __future__ import annotations

from visualtest.previews.bundle import (
    SHA256,
    digest,
    filesystem_path,
    read_json,
    verify_reference,
)
from visualtest.verification.aquifer.reader import load_evidence

from .input_profiles import pack_tree_digest
from .paths import _files, _reference, _safe_path

PRESET_PATH = "data/terrarium_expanded/worldgen/world_preset/earth.json"


def _canonical_pack_order(manifest, order):
    """Bind Loom's per-launch common-pack name to its verified resource bytes."""
    runtime = manifest.get("runtime", {})
    fingerprints = {
        entry["id"]: entry for entry in runtime.get("contentFingerprints", [])
    }
    aliases = {}
    for mod in runtime.get("mods", []):
        if (
            mod.get("generated_terrarium_common_container") is not True
            or mod.get("allowed") is not True
        ):
            continue
        fingerprint = fingerprints.get(mod["id"], {})
        if fingerprint.get(
            "canonical_id"
        ) != "terrarium-common-development" or not SHA256.fullmatch(
            str(fingerprint.get("code_resources_sha256", ""))
        ):
            raise ValueError(
                "Generated common pack lacks verified code and resource bytes"
            )
        aliases[mod["id"]] = "terrarium-common-development"
    return [aliases.get(identifier, identifier) for identifier in order]


def _identity(retained, prepared, receipt, source_inventory):
    """Audit staged, installed, active and saved pack identities before comparing."""

    manifest = read_json(retained / "manifest.json", max_bytes=32 * 1024 * 1024)
    saved = read_json(retained / "saved-settings.json")
    configuration = read_json(retained / "configuration/source-identity.json")
    if manifest.get("configurationSource") != configuration:
        raise ValueError("Manifest and retained pack configuration differ")
    packs, installed = configuration.get("packs"), manifest.get("installedWorldPacks")
    if (
        not isinstance(packs, list)
        or not packs
        or not isinstance(installed, list)
        or len(packs) != len(installed)
    ):
        raise ValueError("Missing staged or installed pack identity")
    pack_files = []
    for staged, actual in zip(packs, installed, strict=True):
        if (
            staged.get("id") != "server-earth"
            or staged.get("path") != "configuration/datapack/server-earth"
        ):
            raise ValueError("Unsupported aquifer experiment pack")
        root = _safe_path(retained / staged["path"])
        sha = pack_tree_digest(filesystem_path(root))
        if (
            staged.get("sha256") != sha
            or actual.get("id") != staged["id"]
            or actual.get("sha256") != sha
        ):
            raise ValueError("Staged and installed pack bytes differ")
        if read_json(root / PRESET_PATH) != prepared["preset"] or digest(
            root / PRESET_PATH
        ) != digest(retained / "configuration/resolved-earth-preset.json"):
            raise ValueError(
                "Staged pack preset differs from the expected resolved preset"
            )
        pack_files.append(
            {
                "id": staged["enabled_id"],
                "files": {
                    path.relative_to(root).as_posix(): digest(path)
                    for path in _files(root)
                },
            }
        )
    active_order = [
        item["id"] for item in manifest.get("world", {}).get("loaded_packs", [])
    ]
    if (
        not active_order
        or saved.get("savedWorld", {}).get("enabled_packs") != active_order
        or [value for value in active_order if value.startswith("file/")]
        != [item["id"] for item in pack_files]
    ):
        raise ValueError("Active, saved and staged pack order differs")
    comparable = manifest.get("comparabilityIdentity", {})
    runtime = {
        key: comparable.get(key)
        for key in ("runtime", "javaVersion", "javaVendor", "mappingRecoveryAssets")
    }
    if any(value is None for value in runtime.values()):
        raise ValueError("Missing observed runtime or recovery resource identity")
    runtime["loadedPackOrder"] = _canonical_pack_order(manifest, active_order)
    runtime["packOrderPolicy"] = (
        "Only Loom common-container IDs with verified marker, loaded-code origin and code/resource fingerprints are canonicalized; raw active and saved orders remain retained."
    )
    return {
        "seed": manifest["world"].get("actual_seed"),
        "preset": read_json(retained / "configuration/resolved-earth-preset.json"),
        "runtime": runtime,
        "sourceIdentity": source_inventory,
        "packs": pack_files,
        "footprint": receipt["footprint"],
        "region": read_json(retained / "scenario.json")["region"],
        "resources": {
            item["resource"]: item["sha256"] for item in receipt["resources"]
        },
    }


def _load_capture(attempt, prepared):
    index = read_json(attempt / "verification.json")
    retained = attempt / "worlds" / index["worlds"][0]["id"]
    receipt = read_json(
        retained / "verification-observations.json", max_bytes=32 * 1024 * 1024
    )
    evidence = receipt["probes"]["aquifers"]["evidence"]
    request = read_json(attempt / "inputs/verification-request.json")
    observation = load_evidence(retained, evidence, request, receipt)
    generation = prepared["settings"]["generation"]
    expected_mode = (
        "off"
        if not generation["aquifers"]
        else "water_and_lava"
        if generation["lava_aquifers"]
        else "water_only"
    )
    manifest = read_json(retained / "manifest.json", max_bytes=32 * 1024 * 1024)
    saved = read_json(retained / "saved-settings.json")
    if any(
        mode != expected_mode
        for mode in (
            observation.get("effectiveMode"),
            manifest.get("world", {}).get("aquifer_mode"),
            saved.get("savedWorld", {}).get("aquifer_mode"),
        )
    ):
        raise ValueError("Observed, active or persisted effective aquifer mode differs")
    inventories = {}
    for name, filename in (
        ("generation", "source-inventory.json"),
        ("model", "model-source-inventory.json"),
    ):
        ref = evidence.get(
            "sourceInventory" if name == "generation" else "modelSourceInventory"
        )
        if (
            not isinstance(ref, dict)
            or ref.get("path") != "verification/aquifers/" + filename
        ):
            raise ValueError("Aquifer capture is missing consumed source identity")
        inventory_path = verify_reference(retained, ref)
        if filesystem_path(inventory_path).stat().st_size != ref.get("bytes"):
            raise ValueError("Aquifer inventory byte length differs")
        inventories[name] = read_json(inventory_path, max_bytes=32 * 1024 * 1024)
    return (
        observation,
        _identity(retained, prepared, receipt, inventories),
        _reference(
            attempt.parent.parent, verify_reference(retained, evidence["columns"])
        ),
    )
