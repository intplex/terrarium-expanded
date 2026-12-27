"""Conservative, offline input attribution for two verified preview bundles.

Equal URLs, cache contents, Git commits and successful samples are not equality
proofs. This reader uses the generation-time decoder byte inventories, including
OSM regions, separately from code, effective settings, packs and registry data.
Different read sets remain descriptive: current receipts do not freeze their
union before both producers run. Replay inventories never fill that gap.
"""

from __future__ import annotations

import json
import re

from visualtest.previews.bundle import SHA256, read_json, verify_reference

SOURCE_PATH = ("dimensions", "minecraft:overworld", "generator", "biome_source")
RUNTIME_KEYS = (
    "javaVersion",
    "javaVendor",
    "minecraftVersion",
    "requestedIntegration",
    "effectiveIntegration",
)
_MISSING = {"unavailable": True}


def _encoded(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _equal(left, right):
    # In JSON a boolean and an integer are different values.
    return _encoded(left) == _encoded(right)


def _leaves(value, prefix=""):
    if isinstance(value, dict) and value:
        for key in sorted(value):
            yield from _leaves(value[key], f"{prefix}.{key}" if prefix else key)
    else:
        yield prefix, value


def _source(preset):
    for key in SOURCE_PATH:
        if not isinstance(preset, dict) or key not in preset:
            return {}
        preset = preset[key]
    return preset if isinstance(preset, dict) else {}


def _profiles(bundle):
    """Read immutable input references relative to each worker's own root."""
    if bundle.index["kind"] == "preview":
        records = [(bundle.root, bundle.index["inputs"])]
    else:
        records = []
        for tile in bundle.index["tiles"]:
            result_path = verify_reference(bundle.root, tile["workerResult"])
            result = read_json(result_path)
            records.append((result_path.parent, result["inputs"]))
    profiles = []
    for root, inputs in records:
        inventory = read_json(verify_reference(root, inputs["inventory"]))
        preset = read_json(verify_reference(root, inputs["preset"]))
        effective = read_json(verify_reference(root, inputs["effectiveSettings"]))
        profiles.append(
            {
                "inventory": inventory,
                "preset": preset,
                "presetSha256": inputs["preset"]["sha256"],
                "settings": effective["settings"],
            }
        )
    return profiles


def _settings_path(name, source):
    aliases = {
        "requested_max_mountain_y": "max_mountain_y",
        "requested_biome_integration": "biome_integration",
    }
    head, *rest = name.split(".")
    mapped = aliases[head] if head in aliases else head
    if mapped in source or head in aliases:
        return ".".join(("preset", mapped, *rest))
    return "settings." + name


def _code(inventory):
    code = inventory.get("codeIdentity")
    if (
        not isinstance(code, dict)
        or code.get("status") != "complete"
        or not SHA256.fullmatch(str(code.get("sourceTreeSha256", "")))
    ):
        return None
    if not isinstance(code.get("policy"), str) or not code["policy"]:
        return None
    return {key: code.get(key) for key in ("sourceTreeSha256", "policy", "scope")}


def _resources(inventory):
    resources = inventory.get("resources")
    if not isinstance(resources, list) or not resources:
        return None
    result = {}
    for value in resources:
        key = value.get("resource")
        if (
            not isinstance(key, str)
            or not key
            or key in result
            or not SHA256.fullmatch(str(value.get("sha256", "")))
        ):
            return None
        result[key] = value["sha256"]
    return result


def _packs(profile):
    packs = profile["inventory"].get("packOrder")
    if not isinstance(packs, list):
        return None
    result, identifiers = [], set()
    for pack in packs:
        if not isinstance(pack, dict):
            return None
        identifier = pack.get("id")
        if (
            not isinstance(identifier, str)
            or not identifier
            or identifier in identifiers
            or not isinstance(pack.get("origin"), str)
            or not pack["origin"]
            or not SHA256.fullmatch(str(pack.get("sha256", "")))
        ):
            return None
        identifiers.add(identifier)
        result.append({key: pack.get(key) for key in ("id", "origin", "sha256")})
    return result


def _retained_configuration(profiles):
    """Compare only archived configuration, not mutable geographic cache copies."""
    records = {}
    for profile in profiles:
        for ref in profile["inventory"].get("retainedRuntimeInputs", []):
            parts = ref["path"].split("/")
            if "config" not in parts:
                continue
            name = "/".join(parts[parts.index("config") :])
            records.setdefault(name, set()).add(ref["sha256"])
    return {name: sorted(versions) for name, versions in sorted(records.items())}


def _recovery_caches(profiles):
    """Later cache copies are provenance; consumed versions come from generation."""
    records = {}
    for profile in profiles:
        for ref in profile["inventory"].get("retainedRuntimeInputs", []):
            if "/bad_tile_registry/" in ref["path"]:
                name = ref["path"].split("/bad_tile_registry/", 1)[1]
                records.setdefault(name, set()).add(ref["sha256"])
    return {name: sorted(versions) for name, versions in sorted(records.items())}


def _configuration_support(profiles, tiles):
    missing = []
    for number, profile in enumerate(profiles):
        retained = _retained_configuration([profile])
        has_config = "config/terrarium-expanded.properties" in retained
        quality = tiles[number].quality if number < len(tiles) else None
        if quality:
            records = quality["generationInventory"]["inventory"]["records"]
            has_config = has_config or any(
                r["dataset"] == "runtime-config"
                and r["versions"]
                and r["outcomes"] == ["decoded"]
                for r in records
            )
        if not has_config:
            missing.append(number)
    return missing


def _source_inputs(bundle):
    records, incomplete = {}, []
    for number, tile in enumerate(bundle.tiles):
        if not tile.quality:
            incomplete.append(
                {"tile": number, "reason": "generation-inventory-unavailable"}
            )
            continue
        inventory = tile.quality["generationInventory"]["inventory"]
        for record in inventory["records"]:
            key = tuple(
                record.get(name) for name in ("dataset", "provider", "zoom", "resource")
            )
            value = records.setdefault(key, {"versions": set(), "outcomes": set()})
            value["versions"].update(
                (v["sha256"], v["bytes"]) for v in record["versions"]
            )
            value["outcomes"].update(record["outcomes"])
        if not inventory["stableBatchIdentity"]:
            incomplete.append(
                {"tile": number, "reason": "incomplete-or-unstable-generation-identity"}
            )
    result = []
    for key in sorted(records, key=_encoded):
        value = records[key]
        result.append(
            {
                **dict(zip(("dataset", "provider", "zoom", "resource"), key)),
                "versions": [
                    {"sha256": h, "bytes": n} for h, n in sorted(value["versions"])
                ],
                "outcomes": sorted(value["outcomes"]),
            }
        )
    if not result:
        incomplete.append({"reason": "no-observed-input-byte-identities"})
    return result, incomplete


def _presentation(bundle, profiles):
    plan = read_json(verify_reference(bundle.root, bundle.index["plan"]))
    legends = {}
    for name, layer in bundle.index.get("layers", {}).items():
        legend = layer.get("legend", {})
        legends[name] = {
            key: value
            for key, value in legend.items()
            if key not in {"data", "report", "coverage", "sourceSupport"}
        }
    return {
        "layers": plan.get("layers"),
        "renderOptions": plan.get("renderOptions"),
        "legends": legends,
        "sourceProvenance": plan.get("sourceProvenance"),
        "presetSource": profiles[0]["settings"].get("preset_source")
        if profiles
        else None,
    }


def assess_identity(before, after, allow_changes=()):
    """Return classification and every unexpected or declared input difference.

    Inputs expose ``root``, ``index`` and verified ``tiles``. Allowances are
    ``code`` or exact scalar ``preset.*`` leaves relative to the overworld biome
    source. They never exempt seed, resources, pack aggregates or source bytes.
    ``presentationDifferences`` do not affect attribution. Missing proof is an
    unallowed difference even when both parents omit the same evidence.
    """
    left, right = _profiles(before), _profiles(after)
    sources = [_source(p["preset"]) for p in [*left, *right]]
    known_paths = {
        "preset." + name
        for source in sources
        for name, value in _leaves(source)
        if name and not isinstance(value, (dict, list))
    }
    allowed = set(allow_changes)
    for path in allowed:
        if path != "code" and (
            not isinstance(path, str)
            or not re.fullmatch(r"preset\.[a-z0-9_]+(?:\.[a-z0-9_]+)*", path)
            or path == "preset.seed"
            or path not in known_paths
        ):
            raise ValueError(
                f"--allow-change requires code or an exact resolved preset scalar path: {path}"
            )

    differences, presentation = [], []

    def add(path, a, b, *, permit=False, reason="input-values-differ"):
        differences.append(
            {
                "path": path,
                "before": a,
                "after": b,
                "allowed": bool(permit),
                "reason": reason,
            }
        )

    def compare(path, a, b, *, permit=False, required=False):
        if required and (a is None or b is None):
            add(path, a, b, reason="input-identity-unavailable")
        elif not _equal(a, b):
            add(path, a, b, permit=permit)

    def tree(prefix, a, b, *, preset=False):
        a_leaves, b_leaves = dict(_leaves(a)), dict(_leaves(b))
        for name in sorted(a_leaves.keys() | b_leaves.keys()):
            path = f"{prefix}.{name}" if name else prefix
            permit = path in allowed if preset else False
            compare(
                path,
                a_leaves.get(name, _MISSING),
                b_leaves.get(name, _MISSING),
                permit=permit,
            )

    if not left or not right:
        add("profiles", len(left), len(right), reason="no-completed-profile-evidence")
    else:
        a, b = left[0], right[0]
        a_source, b_source = _source(a["preset"]), _source(b["preset"])
        if not a_source or not b_source:
            add(
                "preset", a_source, b_source, reason="resolved-biome-source-unavailable"
            )
        tree("preset", a_source, b_source, preset=True)

        # Every other dimension, generator setting and extra preset field stays strict.
        def other_preset(preset):
            result = json.loads(_encoded(preset))
            node = result
            for key in SOURCE_PATH[:-1]:
                if not isinstance(node, dict):
                    return result
                node = node.get(key, {})
            if isinstance(node, dict):
                node.pop(SOURCE_PATH[-1], None)
            return result

        tree("resolvedPreset", other_preset(a["preset"]), other_preset(b["preset"]))
        sa = {k: v for k, v in a["settings"].items() if k != "preset_source"}
        sb = {k: v for k, v in b["settings"].items() if k != "preset_source"}
        ea, eb = dict(_leaves(sa)), dict(_leaves(sb))
        source_names = {**a_source, **b_source}
        for name in sorted(ea.keys() | eb.keys()):
            path = _settings_path(name, source_names)
            compare(
                "effective." + path,
                ea.get(name, _MISSING),
                eb.get(name, _MISSING),
                permit=path in allowed,
            )

        ca, cb = _code(a["inventory"]), _code(b["inventory"])
        if ca is None or cb is None:
            add(
                "code",
                a["inventory"].get("codeIdentity"),
                b["inventory"].get("codeIdentity"),
                reason="code-byte-identity-unavailable",
            )
        else:
            compare(
                "code.sourceTreeSha256",
                ca["sourceTreeSha256"],
                cb["sourceTreeSha256"],
                permit="code" in allowed,
            )
            for key in ("policy", "scope"):
                compare("code." + key, ca[key], cb[key])
        for key in RUNTIME_KEYS:
            va, vb = a["inventory"].get(key), b["inventory"].get(key)
            compare(
                "runtime." + key,
                va if isinstance(va, str) and va.strip() else None,
                vb if isinstance(vb, str) and vb.strip() else None,
                permit=(
                    key in {"requestedIntegration", "effectiveIntegration"}
                    and "preset.biome_integration" in allowed
                ),
                required=True,
            )
        compare(
            "resources",
            _resources(a["inventory"]),
            _resources(b["inventory"]),
            required=True,
        )
        pa, pb = _packs(a), _packs(b)
        if pa is None or pb is None:
            add("packs", pa, pb, reason="pack-byte-identity-unavailable")
        elif not _equal(pa, pb):
            # A player-preset pack consists of exactly the retained original preset
            # file. Verify that identity before normalizing an allowed scalar edit.
            preset_changes = differences[:]
            all_preset_allowed = all(
                d["allowed"]
                for d in preset_changes
                if d["path"].startswith(("preset.", "resolvedPreset."))
            )
            can_normalize = len(pa) == len(pb)
            for number in range(min(len(pa), len(pb))):
                p, q = pa[number], pb[number]
                equal_except_digest = {k: v for k, v in p.items() if k != "sha256"} == {
                    k: v for k, v in q.items() if k != "sha256"
                }
                exact_preset = (
                    p["origin"] == q["origin"] == "player-preset"
                    and p["sha256"] == a["presetSha256"]
                    and q["sha256"] == b["presetSha256"]
                )
                safe = equal_except_digest and exact_preset and all_preset_allowed
                can_normalize = can_normalize and (_equal(p, q) or safe)
            add(
                "packs",
                pa,
                pb,
                permit=can_normalize,
                reason="verified-player-preset-only"
                if can_normalize
                else "pack-bytes-differ-beyond-proven-allowed-edits",
            )
        if (
            a["inventory"].get("surfaceBiomes") is not None
            and b["inventory"].get("surfaceBiomes") is not None
        ):
            tree(
                "surfaceBiomes",
                a["inventory"]["surfaceBiomes"],
                b["inventory"]["surfaceBiomes"],
            )

        # The reader rejects mixed regional settings/resources. Also certify code,
        # packs and runtimes across every attempt, without depending on partition.
        for side, profiles in (("before", left), ("after", right)):
            first = profiles[0]
            for number, profile in enumerate(profiles[1:], 1):
                for key, baseline, actual in (
                    ("code", _code(first["inventory"]), _code(profile["inventory"])),
                    ("packs", _packs(first), _packs(profile)),
                    (
                        "runtime",
                        {k: first["inventory"].get(k) for k in RUNTIME_KEYS},
                        {k: profile["inventory"].get(k) for k in RUNTIME_KEYS},
                    ),
                ):
                    if not _equal(baseline, actual):
                        add(
                            f"{side}.attempts.{number}.{key}",
                            baseline,
                            actual,
                            reason="mixed-input-identities-within-parent",
                        )

    compare(
        "retainedConfiguration",
        _retained_configuration(left),
        _retained_configuration(right),
    )
    missing_a = _configuration_support(left, before.tiles)
    missing_b = _configuration_support(right, after.tiles)
    if missing_a or missing_b:
        add(
            "runtimeConfiguration.support",
            missing_a,
            missing_b,
            reason="generation-config-not-pinned-for-every-completed-attempt",
        )
    for side, profiles in (("before", left), ("after", right)):
        mixed = {
            name: versions
            for name, versions in _retained_configuration(profiles).items()
            if len(versions) != 1
        }
        if mixed:
            add(
                side + ".retainedConfiguration",
                mixed,
                None,
                reason="mixed-retained-configuration-within-parent",
            )
    a_sources, a_incomplete = _source_inputs(before)
    b_sources, b_incomplete = _source_inputs(after)
    if a_incomplete or b_incomplete:
        add(
            "sources.support",
            a_incomplete,
            b_incomplete,
            reason="generation-inputs-unverified-or-unstable",
        )
    a_keys = {
        tuple(r[k] for k in ("dataset", "provider", "zoom", "resource"))
        for r in a_sources
    }
    b_keys = {
        tuple(r[k] for k in ("dataset", "provider", "zoom", "resource"))
        for r in b_sources
    }
    if a_keys != b_keys:
        add(
            "sources.readSet",
            [
                r
                for r in a_sources
                if tuple(r[k] for k in ("dataset", "provider", "zoom", "resource"))
                not in b_keys
            ],
            [
                r
                for r in b_sources
                if tuple(r[k] for k in ("dataset", "provider", "zoom", "resource"))
                not in a_keys
            ],
            reason="different-read-sets-without-frozen-union-evidence",
        )
    aa = {
        tuple(r[k] for k in ("dataset", "provider", "zoom", "resource")): r
        for r in a_sources
    }
    bb = {
        tuple(r[k] for k in ("dataset", "provider", "zoom", "resource")): r
        for r in b_sources
    }
    for number, key in enumerate(sorted(a_keys & b_keys, key=_encoded)):
        compare(f"sources.records.{number}", aa[key], bb[key])

    ap, bp = _presentation(before, left), _presentation(after, right)
    for key in sorted(ap.keys() | bp.keys()):
        if not _equal(ap.get(key), bp.get(key)):
            presentation.append(
                {"path": key, "before": ap.get(key), "after": bp.get(key)}
            )
    return {
        "classification": "controlled"
        if all(d["allowed"] for d in differences)
        else "descriptive",
        "allowedChanges": sorted(allowed),
        "differences": differences,
        "presentationDifferences": presentation,
        "builds": {
            "before": left[0]["inventory"].get("codeIdentity") if left else None,
            "after": right[0]["inventory"].get("codeIdentity") if right else None,
            "limitation": "Recorded source-tree bytes and runtime versions identify the build request. Receipts do not attest compiled artifact bytes or transitive dependency bytes.",
        },
        "retainedRecoveryCaches": {
            "before": _recovery_caches(left),
            "after": _recovery_caches(right),
            "limitation": "These are later cache copies, not generation-time input proof. Consumed recovery-registry-cache versions are compared in sources.records.",
        },
        "sourceIdentity": {
            "scope": "conservative-batch",
            "beforeObservedKeys": len(a_sources),
            "afterObservedKeys": len(b_sources),
            "sameReadSet": a_keys == b_keys,
            "frozenUnionEvidence": "not-recorded",
            "limitation": "Matching generation inventories establish observed batch input equality only. Different read sets require frozen-source evidence covering their union. Later caches and replay cannot establish it.",
        },
    }
