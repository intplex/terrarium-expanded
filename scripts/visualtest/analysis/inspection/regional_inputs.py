"""Validate regional field policies, retained inputs and consumed source identities."""

from __future__ import annotations

from visualtest.previews.bundle import (
    BASE_FIELDS,
    TYPES,
    VerifiedTile,
    _verify_biome_metadata,
    _verify_effective_settings,
    entry,
    filesystem_path,
    read_json,
    verify_reference,
)

from .metadata import _public_metadata


def verify_fields(receipt, count, fields):
    """Merge field declarations only when encoding and validity policies agree."""
    metadata = receipt.get("fields")
    if not isinstance(metadata, dict) or not BASE_FIELDS.keys() <= metadata.keys():
        raise ValueError("Regional receipt is missing base fields")
    if ("biomeId" in metadata) != ("biomeIdValid" in metadata):
        raise ValueError("Regional biome fields require their paired validity mask")
    if "biomeId" in metadata:
        _verify_biome_metadata(metadata)
    for name, field in metadata.items():
        if not isinstance(field, dict):
            raise ValueError("Invalid regional field metadata")
        primitive = field.get("type")
        if (
            primitive not in TYPES
            or field.get("shape")
            != [receipt["grid"]["height"], receipt["grid"]["width"]]
            or type(field.get("decodedLength")) is not int
            or field["decodedLength"] != count * TYPES[primitive][0]
        ):
            raise ValueError("Regional field encoding differs from its grid")
        if name in BASE_FIELDS and primitive != BASE_FIELDS[name]:
            raise ValueError("Regional base field has an unsupported primitive")
        if field.get("role") == "validity":
            if (
                primitive != "uint8"
                or field.get("units") != "validity-code"
                or field.get("codes")
                != {"0": "unobserved", "1": "valid", "2": "inapplicable"}
            ):
                raise ValueError("Regional validity metadata uses unsupported codes")
        elif (
            field.get("validity") not in metadata
            or metadata[field["validity"]].get("role") != "validity"
        ):
            raise ValueError("Regional field has no validity mask")
        if name == "waterBodyKind" and field.get("codes") != {
            "0": "NONE",
            "1": "LAKE",
            "2": "RIVER",
        }:
            raise ValueError("Regional water kind metadata uses unsupported codes")
        if field.get("role") != "validity":
            public = _public_metadata(field)
            if name in fields and any(
                fields[name].get(key) != public.get(key)
                for key in ("units", "type", "codes")
            ):
                raise ValueError("Regional field policies disagree")
            fields.setdefault(name, public)


def verify_profile(
    attempt_root, result, request, plan, scenario, shared_settings, shared_identity
):
    """Verify all archived inputs even when their numeric tile is outside the selection."""
    inputs = result.get("inputs")
    if (
        not isinstance(inputs, dict)
        or not {"scenario", "preset", "effectiveSettings", "inventory"} <= inputs.keys()
    ):
        raise ValueError("Regional worker did not retain input identities")
    for input_reference in inputs.values():
        verify_reference(attempt_root, input_reference)
    if inputs["scenario"]["sha256"] != plan["scenario"]["sha256"]:
        raise ValueError("Regional worker scenario differs from the frozen plan")
    effective = read_json(verify_reference(attempt_root, inputs["effectiveSettings"]))
    inventory = read_json(verify_reference(attempt_root, inputs["inventory"]))
    entry(effective, "preview-effective-settings")
    entry(inventory, "preview-input-inventory")
    if (
        effective["id"] != request["id"]
        or inventory["id"] != request["id"]
        or inventory.get("codeIdentity") != request.get("codeIdentity")
    ):
        raise ValueError("Regional worker input identity differs from request")
    settings = effective.get("settings")
    if not isinstance(settings, dict):
        raise ValueError("Regional effective settings must be an object")
    _verify_effective_settings(settings, scenario)
    if (
        settings.get("seed") != scenario.get("seed")
        or shared_settings is not None
        and shared_settings != settings
    ):
        raise ValueError("Regional tiles contain different effective profiles")
    shared_settings = settings
    for category in ("resources", "retainedRuntimeInputs"):
        if (
            not isinstance(inventory.get(category), list)
            or len(inventory[category]) > 4096
        ):
            raise ValueError("Regional worker has no bounded retained input inventory")
        for input_reference in inventory[category]:
            input_path = verify_reference(attempt_root, input_reference)
            if "bytes" in input_reference and (
                type(input_reference["bytes"]) is not int
                or input_reference["bytes"]
                != filesystem_path(input_path).stat().st_size
            ):
                raise ValueError("Regional retained input byte length differs")
    identity = {
        key: inventory.get(key)
        for key in (
            "javaVersion",
            "javaVendor",
            "minecraftVersion",
            "packOrder",
            "surfaceBiomes",
        )
    }
    identity.update(
        resolvedPresetSha256=inputs["preset"]["sha256"],
        resources=sorted(
            (item.get("resource", item["path"]), item["sha256"])
            for item in inventory["resources"]
        ),
    )
    if shared_identity is not None and shared_identity != identity:
        raise ValueError(
            "Regional tiles contain incompatible runtime or resource identities"
        )
    shared_identity = identity
    return settings, identity, inventory


def verify_source_evidence(attempt_root, receipt, request, inventory, source_versions):
    """Retain uncertainty and reject mixed observed versions of one source key."""
    from visualtest.previews.source_quality import (
        is_derived_registry_cache,
        verify_quality,
    )

    quality = verify_quality(attempt_root, VerifiedTile(receipt, {}), request)
    if quality is not None:
        if inventory.get("sourceQuality") != receipt["sourceQuality"]:
            raise ValueError("Regional inventory and receipt source evidence disagree")
        for record in quality["generationInventory"]["inventory"]["records"]:
            if is_derived_registry_cache(record):
                continue
            key = tuple(
                record.get(name) for name in ("dataset", "provider", "zoom", "resource")
            )
            versions = source_versions.setdefault(key, set())
            versions.update(
                (version["sha256"], version["bytes"]) for version in record["versions"]
            )
            if len(versions) > 1:
                raise ValueError(
                    "Regional tiles contain mixed consumed source byte versions"
                )
