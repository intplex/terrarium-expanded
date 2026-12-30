"""Verified identity operations for aquifer behavior."""

from __future__ import annotations

import json
from copy import deepcopy
from typing import Any
from urllib.parse import urlsplit

from visualtest.previews.bundle import SHA256, integer

from .policy import PATCH_PATH, PRESET_PATH


def _encoded(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def effective_mode(preset):
    generation = preset["dimensions"]["minecraft:overworld"]["generator"][
        "biome_source"
    ]["generation"]
    for field in ("aquifers", "lava_aquifers"):
        if type(generation.get(field)) is not bool:
            raise ValueError(f"Resolved preset requires boolean generation.{field}")
    return (
        "off"
        if not generation["aquifers"]
        else "water_and_lava"
        if generation["lava_aquifers"]
        else "water_only"
    )


def _source_identity(inventory):
    # Generation and the later read-only modeled-bed sampling have separate
    # inventories. Neither phase may borrow identity from the other.
    if isinstance(inventory, dict) and set(inventory) == {"generation", "model"}:
        model = inventory["model"]
        # All model reads can hit snapshots already observed during generation.
        # An explicitly empty model scope is not a missing generation identity.
        if (
            isinstance(model, dict)
            and type(model.get("schemaVersion")) is int
            and model.get("schemaVersion") == 1
            and model.get("kind") == "source-input-inventory"
            and model.get("scope") == "conservative-batch"
            and model.get("identityPolicy") == "sha256-of-exact-decoder-input-bytes-v1"
            and model.get("records") == []
            and model.get("recordCount") == 0
            and model.get("changedKeys") == 0
            and model.get("missingKeys") == 0
            and model.get("stableBatchIdentity") is False
        ):
            return [
                ("generation", _source_identity(inventory["generation"])),
                ("model", []),
            ]
        return [
            (phase, _source_identity(inventory[phase]))
            for phase in ("generation", "model")
        ]
    if (
        not isinstance(inventory, dict)
        or type(inventory.get("schemaVersion")) is not int
        or inventory.get("schemaVersion") != 1
        or inventory.get("kind") != "source-input-inventory"
        or inventory.get("scope") != "conservative-batch"
        or inventory.get("identityPolicy") != "sha256-of-exact-decoder-input-bytes-v1"
        or inventory.get("stableBatchIdentity") is not True
        or inventory.get("changedKeys") != 0
        or inventory.get("missingKeys") != 0
    ):
        raise ValueError("Missing or unstable consumed source byte identities")
    records = inventory.get("records")
    if (
        not isinstance(records, list)
        or not 1 <= len(records) <= 65536
        or inventory.get("recordCount") != len(records)
    ):
        raise ValueError("Missing or invalid consumed source records")
    result = {}
    for record in records:
        if not isinstance(record, dict) or any(
            not isinstance(record.get(k), str) or not record[k]
            for k in ("dataset", "provider", "resource")
        ):
            raise ValueError("Consumed source requires dataset, provider and resource")
        provider = urlsplit(record["provider"])
        if (
            record["provider"] == "unavailable"
            or provider.username
            or provider.password
            or provider.query
            or provider.fragment
        ):
            raise ValueError(
                "Consumed source provider is unavailable or contains credentials"
            )
        zoom = integer(record.get("zoom"), "source zoom", -1, 30)
        versions = record.get("versions")
        if (
            record.get("outcomes") != ["decoded"]
            or record.get("changedBytes") is not False
            or not isinstance(versions, list)
            or len(versions) != 1
            or not isinstance(versions[0], dict)
            or not SHA256.fullmatch(str(versions[0].get("sha256", "")))
        ):
            raise ValueError(
                "Consumed source is missing, changed or lacks decoder byte identity"
            )
        version = versions[0]
        integer(version.get("bytes"), "source bytes", 0, (1 << 63) - 1)
        integer(record.get("observations"), "source observations", 1, (1 << 63) - 1)
        key = (record["dataset"], record["provider"], zoom, record["resource"])
        if key in result:
            raise ValueError("Duplicate consumed source key")
        result[key] = (version["sha256"], version["bytes"])
    return sorted(result.items())


def _coverage(footprint):
    if not isinstance(footprint, dict) or footprint.get("complete") is not True:
        raise ValueError("Missing indexed FULL footprint")
    chunks = footprint.get("chunks")
    if not isinstance(chunks, list) or not chunks or len(chunks) > 65536:
        raise ValueError("Missing indexed FULL chunks")
    indexed = set()
    for chunk in chunks:
        if (
            not isinstance(chunk, dict)
            or chunk.get("complete") is not True
            or chunk.get("generation_failed") is not False
        ):
            raise ValueError("A requested chunk was not FULL")
        coordinate = (
            integer(chunk.get("x"), "FULL X", -(1 << 27), (1 << 27) - 1),
            integer(chunk.get("z"), "FULL Z", -(1 << 27), (1 << 27) - 1),
        )
        if coordinate in indexed:
            raise ValueError("Duplicate indexed FULL chunk")
        indexed.add(coordinate)
    if any(
        footprint.get(k) != len(indexed)
        for k in ("requested_chunk_count", "completed_chunk_count")
    ):
        raise ValueError("FULL chunk counts differ from their index")
    return sorted(indexed)


def _packs(packs):
    if not isinstance(packs, list) or not packs or len(packs) > 256:
        raise ValueError("Missing ordered pack contents")
    ids, result = set(), []
    for pack in packs:
        if (
            not isinstance(pack, dict)
            or not isinstance(pack.get("id"), str)
            or not pack["id"]
            or pack["id"] in ids
        ):
            raise ValueError("Invalid or duplicate ordered pack identity")
        ids.add(pack["id"])
        files = pack.get("files")
        if not isinstance(files, dict) or not files or len(files) > 65536:
            raise ValueError("Missing pack content byte identities")
        for name, sha in files.items():
            if (
                not isinstance(name, str)
                or name.startswith(("/", "\\"))
                or "\\" in name
                or any(p in ("", ".", "..") for p in name.split("/"))
                or ":" in name
                or not SHA256.fullmatch(str(sha))
            ):
                raise ValueError("Invalid pack content path or byte identity")
        result.append((pack["id"], files))
    return result


def compare_identities(primary, control) -> dict[str, Any]:
    """Explain every controlled-input mismatch; only the aquifer boolean may differ."""
    comparisons = []

    def check(field, operation):
        try:
            matched = operation()
            reason = None if matched else f"Paired {field} differ"
        except (ValueError, KeyError, TypeError, AttributeError, IndexError) as error:
            matched, reason = False, str(error)
        record = dict(field=field, status="matched" if matched else "mismatched")
        if reason:
            record["reason"] = reason
        comparisons.append(record)

    def same(field):
        if (
            field not in primary
            or field not in control
            or primary[field] in (None, {}, [])
        ):
            raise ValueError(f"Missing paired {field} identity")
        return _encoded(primary[field]) == _encoded(control[field])

    def preset_check():
        a, b = primary["preset"], deepcopy(control["preset"])
        effective_mode(a)
        effective_mode(b)
        ag = a["dimensions"]["minecraft:overworld"]["generator"]["biome_source"][
            "generation"
        ]
        bg = b["dimensions"]["minecraft:overworld"]["generator"]["biome_source"][
            "generation"
        ]
        if ag["aquifers"] is bg["aquifers"]:
            raise ValueError("Control does not invert generation.aquifers")
        bg["aquifers"] = ag["aquifers"]
        return _encoded(a) == _encoded(b)

    check("preset", preset_check)
    for field in ("seed", "runtime", "region", "resources"):
        check(field, lambda field=field: same(field))
    check(
        "sourceIdentity",
        lambda: _source_identity(primary.get("sourceIdentity"))
        == _source_identity(control.get("sourceIdentity")),
    )
    check(
        "footprint",
        lambda: _coverage(primary.get("footprint"))
        == _coverage(control.get("footprint")),
    )

    def pack_check():
        a, b = _packs(primary.get("packs")), _packs(control.get("packs"))
        if [p[0] for p in a] != [p[0] for p in b]:
            raise ValueError("Loaded pack priority differs")
        changed = []
        for (identifier, af), (_, bf) in zip(a, b, strict=True):
            if af.keys() != bf.keys():
                raise ValueError(f"Pack {identifier} file inventory differs")
            for path in af:
                if af[path] != bf[path]:
                    if path != PRESET_PATH:
                        raise ValueError(
                            f"Unexpected changed pack file {identifier}/{path}"
                        )
                    changed.append((identifier, path))
        if len(changed) != 1:
            raise ValueError("Expected exactly one changed Earth preset pack resource")
        return True

    check("packs", pack_check)
    patch: dict[str, Any] = dict(op="replace", path=PATCH_PATH)
    try:
        patch.update(
            before=effective_mode(primary["preset"]) != "off",
            after=effective_mode(control["preset"]) != "off",
        )
    except (ValueError, KeyError, TypeError):
        pass
    controlled = all(c["status"] == "matched" for c in comparisons)
    return dict(
        controlled=controlled,
        status="matched" if controlled else "mismatched",
        comparisons=comparisons,
        expectedPatch=patch,
        scope="Matching stable decoder inputs establish the observed conservative batches only; unobserved bytes and individual fluid ticking ages remain unknown.",
    )
