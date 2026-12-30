"""Verified reader operations for vegetation."""

from __future__ import annotations

from visualtest.previews.bundle import REGISTRY_ID

from .policy import (
    CATEGORIES,
)


def _id(value, label):
    if (
        not isinstance(value, str)
        or not REGISTRY_ID.fullmatch(value)
        or len(value) > 256
    ):
        raise ValueError(f"Vegetation {label} requires a registry ID")
    return value


def _ids(value):
    if not isinstance(value, list) or len(value) > 65536:
        raise ValueError("Vegetation resolved IDs exceed their bounded policy")
    for item in value:
        _id(item, "policy entry")
    if value != sorted(set(value)):
        raise ValueError("Vegetation resolved IDs must be sorted and unique")
    return set(value)


def _policy(policy):
    if (
        not isinstance(policy, dict)
        or policy.get("minecraftVersion") not in ("1.21.1", "1.21.11")
        or policy.get("precedence") != list(CATEGORIES)
    ):
        raise ValueError("Unsupported vegetation classification policy")
    resolved = policy.get("resolvedBlockIds")
    tags, explicit = policy.get("tagBlockIds"), policy.get("explicitBlockIds")
    if not isinstance(resolved, dict) or set(resolved) != set(CATEGORIES):
        raise ValueError("Vegetation policy requires all resolved category lists")
    if not isinstance(tags, dict) or set(tags) != {
        "minecraft:leaves",
        "minecraft:logs",
        "minecraft:flowers",
        "minecraft:saplings",
    }:
        raise ValueError(
            "Vegetation policy requires resolved leaf/log/flower/sapling tags"
        )
    if not isinstance(explicit, dict) or set(explicit) != {
        "aquatic-plants",
        "land-plants",
    }:
        raise ValueError("Vegetation policy requires versioned explicit plant lists")
    excluded = _ids(policy.get("excludedBlockIds"))
    expected = {
        name: _ids(tags[tag])
        for name, tag in zip(
            CATEGORIES[:4],
            (
                "minecraft:leaves",
                "minecraft:logs",
                "minecraft:flowers",
                "minecraft:saplings",
            ),
        )
    }
    expected.update({name: _ids(ids) for name, ids in explicit.items()})
    result = {name: _ids(ids) for name, ids in resolved.items()}
    if any(result[name] != expected[name] - excluded for name in CATEGORIES):
        raise ValueError(
            "Vegetation resolved categories differ from their published tags/lists"
        )
    return result, excluded
