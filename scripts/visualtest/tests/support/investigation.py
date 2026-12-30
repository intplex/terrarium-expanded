"""Synthetic retained-world columns, fluid intervals and input identities."""

from pathlib import Path


def bundle(width=3, depth=3):
    bounds = {
        "minX": -1,
        "minZ": -1,
        "maxXExclusive": width - 1,
        "maxZExclusive": depth - 1,
    }
    columns = []
    for z in range(-1, depth - 1):
        for x in range(-1, width - 1):
            columns.append(
                {
                    "x": x,
                    "z": z,
                    "groundY": 10,
                    "visibleY": 10,
                    "biomeId": "minecraft:plains",
                    "waterTopY": None,
                    "waterFloorY": None,
                    "surfaceWater": "dry-ground",
                    "fluidIntervals": [],
                    "oceanMonumentBiomeEligible": False,
                    "oceanBiome": False,
                }
            )
    return {
        "bounds": bounds,
        "columns": columns,
        "width": width,
        "depth": depth,
        "sources": None,
        "snapshotTick": 100,
        "manifest": {
            "runId": "example",
            "scenarioId": "test",
            "runtime": {},
            "region": {},
        },
        "root": Path("."),
    }


def water(low, high, source=True, waterlogged=False):
    return {
        "minY": low,
        "maxYExclusive": high,
        "fluidId": "minecraft:water",
        "blockId": "minecraft:water",
        "source": source,
        "waterlogged": waterlogged,
        "amount": 8 if source else 4,
    }


def comparison_bundle():
    """A complete recorded input identity, independent of absolute locations."""
    result = bundle()
    result["sources"] = [{"effectiveSolidTopY": 10} for _ in result["columns"]]
    result["manifest"].update(
        requestedSeed="7123456",
        resolvedPresetSha256="a" * 64,
        mappingRecoveryAssets=[{"path": "recovery.geojson", "sha256": "b" * 64}],
        data={"after": [{"path": "source.png", "sha256": "c" * 64}]},
        serverProperties={"generate-structures": True},
        configurationSource={
            "packs": [
                {"enabled_id": "file/server-earth", "sha256": "d" * 64},
                {"enabled_id": "file/height", "sha256": "e" * 64},
            ]
        },
        world={"dimension_min_y": -64, "dimension_height": 384},
        diagnostics={
            "extractionPolicyVersion": "generated-columns-v1",
            "paletteVersion": "biome-v1",
            "policies": {"ground": "accepted solid"},
        },
    )
    result["manifest"]["region"]["halo"] = {
        "minX": -64,
        "minZ": -64,
        "maxXExclusive": 80,
        "maxZExclusive": 80,
    }
    result["manifest"]["runtime"].update(
        java_version="21.0.8",
        java_vendor="Example JDK",
        contentFingerprints=[
            {
                "id": "mod",
                "canonical_id": "mod",
                "version": "1.0",
                "origin_kind": "PATH",
                "runtime_bytes_available": True,
                "original_artifacts": [
                    {"path": "file:///installation/mod.jar", "sha256": "f" * 64}
                ],
                "runtime_roots": [
                    {"path": "jar:file:///installation/mod.jar!/", "sha256": "1" * 64}
                ],
            }
        ],
    )
    return result
