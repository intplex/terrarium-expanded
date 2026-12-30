"""Offline cross-producer attribution of shared production model dependencies."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from visualtest.previews.bundle import (
    SHA256,
    digest,
    filesystem_path,
    read_json,
    verify_reference,
)
from visualtest.previews.identity import _profiles
from visualtest.previews.source_quality import verify_consumed_inventory

RAW_PRODUCTION_POLICY = "common-loaded-class-bytes-v1"
PRODUCTION_POLICY = "common-loaded-class-canonical-v2"
RUNTIME_POLICIES = {
    "1.21.1": Path(__file__).with_name("parity-runtime-1.21.1-v1.json"),
    "1.21.11": Path(__file__).with_name("parity-runtime-v1.json"),
}
MODEL_RESOURCES = {
    "/data/minecraft/dimension_type/overworld.json",
    "/data/terrarium_expanded/worldgen/noise_settings/earth_overworld.json",
}
PROFILE_EXTRAS = {
    "requested_max_mountain_y",
    "requested_biome_integration",
    "seed",
    "generate_structures",
    "dimension_type",
    "min_y",
    "height",
    "max_terrain_y",
    "noise_settings",
    "minecraft_version",
    "dimension",
    "noise_range",
    "preset_source",
}


def _equal(a, b):
    return json.dumps(a, sort_keys=True, allow_nan=False) == json.dumps(
        b, sort_keys=True, allow_nan=False
    )


def _object(value, label):
    if not isinstance(value, dict):
        raise ValueError(label + " must be a JSON object")
    return value


def _production(value):
    if (
        not isinstance(value, dict)
        or type(value.get("schemaVersion")) is not int
        or value["schemaVersion"] != 1
        or value.get("kind") != "shared-production-identity"
        or value.get("status") != "complete"
        or value.get("policy") not in {RAW_PRODUCTION_POLICY, PRODUCTION_POLICY}
    ):
        return None
    if (
        not SHA256.fullmatch(str(value.get("sha256", "")))
        or type(value.get("classes")) is not int
        or value["classes"] <= 0
    ):
        return None
    result = {key: value[key] for key in ("policy", "sha256", "classes")}
    if value["policy"] == PRODUCTION_POLICY:
        if (
            value.get("rawPolicy") != RAW_PRODUCTION_POLICY
            or not SHA256.fullmatch(str(value.get("rawSha256", "")))
            or value.get("asmVersion") != "9.9"
        ):
            return None
        result["asmVersion"] = value["asmVersion"]
    return result


def _resources(values):
    if not isinstance(values, list):
        return None
    result = {}
    for value in values:
        if not isinstance(value, dict):
            return None
        name = value.get("resource")
        if (
            not isinstance(name, str)
            or name in result
            or not SHA256.fullmatch(str(value.get("sha256", "")))
        ):
            return None
        result[name] = value["sha256"]
    return result if MODEL_RESOURCES <= result.keys() else None


def _tree_digest(path):
    result = hashlib.sha256()
    for child in sorted(
        path.rglob("*"), key=lambda value: value.relative_to(path).as_posix()
    ):
        if child.is_symlink():
            raise ValueError("Redirected installed diagnostic datapack")
        if child.is_file():
            result.update(child.relative_to(path).as_posix().encode("utf-8") + b"\0")
            result.update(digest(child).encode("ascii") + b"\n")
    return result.hexdigest()


def _packs(root, manifest):
    records = _object(
        manifest.get("configurationSource", {}), "Diagnostic configurationSource"
    ).get("packs")
    if not isinstance(records, list):
        return None
    result, identifiers = [], set()
    for pack in records:
        if not isinstance(pack, dict):
            return None
        name, origin, source_hash = (
            pack.get("id"),
            pack.get("origin"),
            pack.get("source_sha256"),
        )
        if (
            not isinstance(name, str)
            or not name
            or name in identifiers
            or origin not in {"player-preset", "starter", "supplied"}
            or not SHA256.fullmatch(str(source_hash or ""))
        ):
            return None
        identifiers.add(name)
        relative = pack.get("path")
        if not isinstance(relative, str):
            return None
        if (
            "\\" in relative
            or any(part in {"", ".", ".."} for part in relative.split("/"))
            or Path(relative).is_absolute()
        ):
            raise ValueError("Unsafe installed diagnostic datapack path")
        path = root.joinpath(*relative.split("/"))
        current = root
        for part in relative.split("/"):
            current = current / part
            if filesystem_path(current).is_symlink():
                raise ValueError("Redirected installed diagnostic datapack path")
        if not path.resolve().is_relative_to(root.resolve()) or not path.exists():
            raise ValueError("Installed diagnostic datapack is unavailable")
        actual = _tree_digest(path) if path.is_dir() else digest(path)
        if actual != pack.get("sha256"):
            raise ValueError("Installed diagnostic datapack SHA-256 mismatch")
        installed = manifest.get("installedWorldPacks")
        if not isinstance(installed, list):
            return None
        matching = [
            value
            for value in installed
            if isinstance(value, dict) and value.get("id") == name
        ]
        if len(matching) != 1 or matching[0].get("sha256") != actual:
            return None
        target = matching[0].get("path")
        if (
            not isinstance(target, str)
            or "\\" in target
            or any(part in {"", ".", ".."} for part in target.split("/"))
            or Path(target).is_absolute()
        ):
            raise ValueError("Unsafe active diagnostic datapack path")
        active_path = root.joinpath(*target.split("/"))
        current = root
        for part in target.split("/"):
            current = current / part
            if filesystem_path(current).is_symlink():
                raise ValueError("Redirected active diagnostic datapack path")
        if (
            not active_path.resolve().is_relative_to(root.resolve())
            or not active_path.exists()
        ):
            return None
        active_hash = (
            _tree_digest(active_path) if active_path.is_dir() else digest(active_path)
        )
        if active_hash != actual:
            raise ValueError("Active diagnostic datapack SHA-256 mismatch")
        result.append({"id": name, "origin": origin, "sha256": source_hash})
    return result


def _preview_packs(inventory):
    values = inventory.get("packOrder")
    if not isinstance(values, list):
        return None
    result, names = [], set()
    for pack in values:
        if (
            not isinstance(pack, dict)
            or not isinstance(pack.get("id"), str)
            or not pack["id"]
            or pack["id"] in names
            or not isinstance(pack.get("origin"), str)
            or not SHA256.fullmatch(str(pack.get("sha256", "")))
        ):
            return None
        names.add(pack["id"])
        result.append({key: pack[key] for key in ("id", "origin", "sha256")})
    return result


def _records(inventories):
    result, stable = {}, bool(inventories)
    for inventory in inventories:
        stable = stable and inventory["stableBatchIdentity"]
        for record in inventory["records"]:
            key = tuple(
                record.get(name) for name in ("dataset", "provider", "zoom", "resource")
            )
            value = result.setdefault(key, {"versions": set(), "outcomes": set()})
            value["versions"].update(
                (version["sha256"], version["bytes"]) for version in record["versions"]
            )
            value["outcomes"].update(record["outcomes"])
    stable = (
        stable
        and bool(result)
        and all(
            key[2] is not None
            and len(value["versions"]) == 1
            and value["outcomes"] == {"decoded"}
            for key, value in result.items()
        )
    )
    return result, stable


def _record_json(key, value):
    return {
        **dict(zip(("dataset", "provider", "zoom", "resource"), key)),
        "versions": [{"sha256": h, "bytes": n} for h, n in sorted(value["versions"])],
        "outcomes": sorted(value["outcomes"]),
    }


def _runtime_version(runtime):
    version = runtime.get("minecraft_version")
    if version is None:
        version = next(
            (
                value.get("version")
                for value in runtime.get("mods", [])
                if isinstance(value, dict) and value.get("id") == "minecraft"
            ),
            None,
        )
    return version if isinstance(version, str) else None


def _runtime_modules(runtime):
    """Recognize the validated runtime without treating arbitrary mods as tools."""
    policy_path = RUNTIME_POLICIES.get(_runtime_version(runtime) or "")
    if policy_path is None:
        return ["unsupported-minecraft-runtime"], set(), set()
    policy = read_json(policy_path)
    versions = {
        **policy["fabricModules"],
        **policy["observationModules"],
        "minecraft": policy["minecraft"],
        "fabricloader": "0.18.5",
        "fabric-api": policy["fabricApi"],
        "architectury": policy.get("architectury", "19.0.1"),
        "mixinextras": "0.5.3",
        "terrarium_expanded": "1.0-SNAPSHOT",
        "terrarium_expanded_visual_server_test": "1.0.0",
    }
    if policy["minecraft"] == "1.21.11":
        versions["terrarium_expanded_visual_test"] = "1.0.0"
    values = runtime.get("mods")
    if not isinstance(values, list) or not values:
        return ["runtime-mod-inventory-unavailable"], set(), set()
    problems, names, generated = [], set(), set()
    fingerprints = runtime.get("contentFingerprints", [])
    if not isinstance(fingerprints, list):
        fingerprints = []
    for value in values:
        if (
            not isinstance(value, dict)
            or not isinstance(value.get("id"), str)
            or not isinstance(value.get("version"), str)
        ):
            problems.append("malformed-runtime-mod")
            continue
        name, version = value["id"], value["version"]
        if not name or name in names or value.get("allowed") is False:
            problems.append("duplicate-or-rejected-runtime-mod:" + name)
        names.add(name)
        if value.get("generated_terrarium_common_container") is True:
            proof = [
                record
                for record in fingerprints
                if isinstance(record, dict)
                and record.get("id") == name
                and record.get("canonical_id") == "terrarium-common-development"
                and record.get("runtime_bytes_available") is True
                and SHA256.fullmatch(str(record.get("code_resources_sha256", "")))
            ]
            if len(proof) == 1:
                generated.add(name)
            else:
                problems.append("generated-common-content-unverified:" + name)
        elif name == "java":
            if version != str(runtime.get("java_version", "")).split(".")[0]:
                problems.append("java-mod-version-differs")
        elif versions.get(name) != version:
            problems.append("unrecognized-or-unpinned-runtime-mod:" + name)
    if "minecraft" not in names:
        problems.append("minecraft-runtime-mod-unavailable")
    if runtime.get("core_only") is False:
        problems.append("producer-reports-non-core-runtime")
    return problems, names, generated


def _required_dependencies(profiles, observed):
    # Every uncached production terrain sample reads DEM bytes and the recovery
    # registry; service initialization reads the effective runtime configuration.
    required = {"terrarium", "runtime-config", "recovery-rules"}
    if any(
        profile["settings"].get("inland_water", {}).get("enabled") is True
        for profile in profiles
    ):
        required.add("surface-water")
    # OSM is conditional on the matched recovery rules, rather than enabled for
    # every inland coordinate. If either producer read it both must prove it.
    if any(key[0] == "osm-coastline-mask" for key in observed):
        required.add("osm-coastline-mask")
    return required


def assess_identity(bundle, run_root, manifest, results, launcher, source_metadata):
    """Return matched only when every model dependency has controlled byte proof.

    Missing historical evidence is uncontrolled; corrupt retained references and
    failed producer/launcher outcomes are invalid inputs. source_metadata carries
    the parsed stream header and its owning investigationInputs record.
    """
    root = Path(run_root)
    for label, document in (
        ("manifest", manifest),
        ("results", results),
        ("launcher", launcher),
        ("source metadata", source_metadata),
    ):
        _object(document, "Diagnostic " + label)
    for document, field in ((results, "runId"), (launcher, "run_id")):
        if document.get(field) != manifest.get("runId"):
            raise ValueError("Diagnostic producer/launcher run identity differs")
    if results.get("status") != "passed" or launcher.get("status") != "success":
        raise ValueError(
            "Parity requires successful diagnostic producer and launcher outcomes"
        )
    profiles = _profiles(bundle)
    reasons, checks = [], []

    def check(name, left, right, reason="input-values-differ"):
        missing = left is None or right is None
        matched = not missing and _equal(left, right)
        item = {
            "path": name,
            "status": "matched" if matched else "uncontrolled",
            "preview": left,
            "diagnostic": right,
        }
        if not matched:
            item["reason"] = "input-identity-unavailable" if missing else reason
            reasons.append({"path": name, "reason": item["reason"]})
        checks.append(item)

    investigation = _object(
        source_metadata.get("investigationInputs", {}), "Diagnostic investigationInputs"
    )
    world = _object(manifest.get("world", {}), "Diagnostic world")
    runtime = _object(manifest.get("runtime", {}), "Diagnostic runtime")
    if "mods" in runtime and not isinstance(runtime["mods"], list):
        raise ValueError("Diagnostic runtime.mods must be a JSON array")
    policy = "production-source-reference-v11"
    check(
        "sourcePolicy",
        policy,
        source_metadata.get("policyVersion"),
        "unsupported-source-reference-policy",
    )
    check(
        "investigationSourcePolicy",
        policy,
        investigation.get("sourceReferencePolicyVersion"),
        "unsupported-source-reference-policy",
    )
    check(
        "sourcePolicyAgreement",
        source_metadata.get("policyVersion"),
        investigation.get("sourceReferencePolicyVersion"),
    )
    check(
        "sourceSnapshotTick",
        source_metadata.get("snapshotTick"),
        investigation.get("snapshotTick"),
    )
    check("activeDimension", "minecraft:overworld", investigation.get("dimension"))
    check("worldDimension", world.get("dimension"), investigation.get("dimension"))
    if not profiles:
        check("previewProfiles", None, "required")
    run_production = _production(investigation.get("productionIdentity"))
    run_resources, run_packs = (
        _resources(investigation.get("modelResources")),
        _packs(root, manifest),
    )
    run_preset = world.get("resolved_preset")
    if manifest.get("resolvedPresetPath") is not None:
        run_preset = read_json(
            verify_reference(
                root,
                {
                    "path": manifest["resolvedPresetPath"],
                    "sha256": manifest.get("resolvedPresetSha256"),
                },
            )
        )
        if world.get("resolved_preset") is not None and not _equal(
            run_preset, world["resolved_preset"]
        ):
            raise ValueError(
                "Diagnostic archived preset differs from its active world preset"
            )
    game_version = _runtime_version(runtime)
    policy_path = RUNTIME_POLICIES.get(game_version or "")
    for number, profile in enumerate(profiles):
        prefix = f"profiles.{number}."
        settings = _object(profile["settings"], "Preview effective settings")
        inventory = _object(profile["inventory"], "Preview input inventory")
        check(
            prefix + "productionCode",
            _production(inventory.get("productionIdentity")),
            run_production,
        )
        check(
            prefix + "resources", _resources(inventory.get("resources")), run_resources
        )
        check(prefix + "effectivePacks", _preview_packs(inventory), run_packs)
        check(prefix + "resolvedPreset", profile["preset"], run_preset)
        profile_values = {
            key: value for key, value in settings.items() if key not in PROFILE_EXTRAS
        }
        if "requested_max_mountain_y" in settings:
            profile_values["max_mountain_y"] = settings["requested_max_mountain_y"]
        check(prefix + "profile", profile_values or None, world.get("profile_options"))
        inland = _object(
            settings.get("inland_water", {}), "Preview inland_water settings"
        )
        enabled = inland.get("enabled")
        expected_flags = {
            "terrainFixesMode": settings.get("terrain_fixes"),
            "inlandWaterPlacementEnabled": enabled,
            "waterSuppressionEnabled": bool(
                enabled and inland.get("water_suppression")
            ),
            "waterInfillEnabled": bool(enabled and inland.get("water_infill")),
        }
        for name, expected in expected_flags.items():
            check(prefix + "source." + name, expected, source_metadata.get(name))
            check(prefix + "investigation." + name, expected, investigation.get(name))
        for name, actual in (
            ("seed", world.get("actual_seed")),
            ("dimension_type", investigation.get("dimension")),
            ("min_y", world.get("dimension_min_y")),
            ("height", world.get("dimension_height")),
            ("generate_structures", world.get("generate_structures")),
            ("max_mountain_y", world.get("resolved_max_mountain_y")),
            ("biome_integration", world.get("resolved_biome_integration")),
        ):
            check(prefix + name, settings.get(name), actual)
        for name, actual in (
            ("minecraftVersion", game_version),
            ("javaVersion", runtime.get("java_version")),
            ("javaVendor", runtime.get("java_vendor")),
        ):
            check(prefix + name, inventory.get(name), actual)
    runtime_problems, runtime_mods, generated_packs = _runtime_modules(runtime)
    check("runtimeModifiers", [], runtime_problems, "unverified-runtime-modifiers")
    loaded = world.get("loaded_packs")
    if not isinstance(loaded, list):
        check("loadedPackOrder", None, "recorded effective pack order")
    else:
        malformed = [
            index
            for index, pack in enumerate(loaded)
            if not isinstance(pack, dict)
            or not isinstance(pack.get("id"), str)
            or not pack["id"]
        ]
        check("loadedPackRecords", [], malformed, "malformed-effective-pack-records")
        loaded_ids = [
            pack["id"]
            for pack in loaded
            if isinstance(pack, dict) and isinstance(pack.get("id"), str) and pack["id"]
        ]
        check(
            "loadedPackDuplicates",
            len(loaded_ids),
            len(set(loaded_ids)),
            "duplicate-effective-pack-records",
        )
        file_ids = [
            name[5:]
            for name in loaded_ids
            if isinstance(name, str) and name.startswith("file/")
        ]
        check(
            "loadedPackOrder",
            [pack["id"] for pack in run_packs] if run_packs is not None else None,
            file_ids,
        )
        unsupported = [
            name
            for name in loaded_ids
            if not (
                name == "vanilla"
                or (
                    name == "fabric"
                    and game_version == "1.21.1"
                    and "fabric-api" in runtime_mods
                    and not runtime_problems
                )
                or name == "fabric-convention-tags-v2"
                and name in runtime_mods
                or name in generated_packs
                or name.startswith("file/")
            )
        ]
        if unsupported:
            check(
                "unrecognizedLoadedPacks",
                [],
                unsupported,
                "effective-pack-content-not-accounted-for",
            )
    preview_inventories = []
    for number, tile in enumerate(bundle.tiles):
        if tile.quality is None:
            check(f"sources.preview.{number}", None, "required generation inventory")
        else:
            value = tile.quality["generationInventory"]["inventory"]
            verify_consumed_inventory(value, "preview-generation")
            observed = {
                (row["dataset"], row["provider"], row.get("zoom"), row["resource"])
                for row in value["records"]
            }
            missing = sorted(
                _required_dependencies(profiles, observed)
                - {key[0] for key in observed}
            )
            check(
                f"sources.preview.{number}.requiredDependencies",
                [],
                missing,
                "required-production-dependency-unobserved",
            )
            preview_inventories.append(value)
    reference_inventory = None
    ref = investigation.get("modelSourceInventory")
    if ref is not None:
        path = verify_reference(root, ref)
        if "bytes" in ref and (
            type(ref["bytes"]) is not int
            or ref["bytes"] != filesystem_path(path).stat().st_size
        ):
            raise ValueError("Diagnostic source inventory byte count differs")
        reference_inventory = read_json(path, max_bytes=16 * 1024 * 1024)
        verify_consumed_inventory(reference_inventory, "diagnostic-source-reference")
    a, stable_a = _records(preview_inventories)
    b, stable_b = _records(
        [reference_inventory] if reference_inventory is not None else []
    )
    required = _required_dependencies(profiles, a.keys() | b.keys())
    for side, records in (("preview", a), ("diagnostic", b)):
        missing = sorted(required - {key[0] for key in records})
        check(
            "sources.requiredDependencies." + side,
            [],
            missing,
            "required-production-dependency-unobserved",
        )
    check(
        "sources.stableConsumedBytes",
        True,
        bool(stable_a and stable_b),
        "incomplete-or-unstable-consumed-input-identity",
    )
    a_keys, b_keys = a.keys(), b.keys()
    check(
        "sources.readSet",
        sorted(a_keys, key=str),
        sorted(b_keys, key=str),
        "different-read-sets-without-common-frozen-source-proof",
    )
    for number, key in enumerate(sorted(a_keys & b_keys, key=str)):
        check(
            f"sources.records.{number}",
            _record_json(key, a[key]),
            _record_json(key, b[key]),
            "consumed-input-bytes-differ",
        )
    return {
        "status": "matched" if not reasons else "uncontrolled",
        "classification": "controlled" if not reasons else "descriptive",
        "reasons": reasons,
        "checks": checks,
        "productionCodePolicy": run_production.get("policy")
        if run_production
        else "unavailable",
        "supportedProductionCodePolicies": [RAW_PRODUCTION_POLICY, PRODUCTION_POLICY],
        "productionIdentities": {
            "diagnostic": investigation.get("productionIdentity"),
            "previews": [
                profile["inventory"].get("productionIdentity") for profile in profiles
            ],
        },
        "runtimePolicy": {
            "id": f"fabric-{game_version}-v1" if policy_path else "unsupported",
            "sha256": digest(policy_path) if policy_path else None,
        },
        "intentionalRuntimeDifferences": "Standalone worker, Fabric loader, Squaremap and client/server tools are outside the common production class digest. Java and Minecraft versions remain compared.",
        "sourceIdentity": {
            "scope": "conservative-batch",
            "previewPhase": "preview-generation",
            "diagnosticPhase": "diagnostic-source-reference",
            "previewObservedKeys": len(a),
            "diagnosticObservedKeys": len(b),
            "sameReadSet": a_keys == b_keys,
            "stableMatchingBytes": stable_a and stable_b and a == b,
            "limitation": "Exact decoder inventories identify observed batches only. Cached snapshots, extra read sets, unrecorded inputs and optional replay hashes cannot fill missing strict proof. Original generation-time placement decisions remain unobserved.",
        },
    }
