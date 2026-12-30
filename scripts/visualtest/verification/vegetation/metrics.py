"""Verified metrics operations for vegetation."""

from __future__ import annotations

from .policy import CATEGORIES


def _counts(rows):
    known = [row for row in rows if row["groundY"] is not None]
    leafy = sum(row["categories"]["leaves"]["voxelCount"] > 0 for row in known)
    return dict(
        columns=len(rows),
        knownGroundColumns=len(known),
        unknownGroundColumns=len(rows) - len(known),
        plantedColumns=sum(row["highestPlantCategory"] is not None for row in known),
        bareGroundColumns=sum(row["highestPlantCategory"] is None for row in known),
        leafColumns=leafy,
        leafCover=None if not known else leafy / len(known),
        leafCoverNumerator=leafy,
        leafCoverDenominator=len(known),
        denominator="unique scored columns with known ground; unknown-ground columns excluded",
        waterloggedPlantVoxels=sum(row["waterloggedVoxels"] for row in known),
        categories={
            name: dict(
                columns=sum(row["categories"][name]["voxelCount"] > 0 for row in known),
                voxels=sum(row["categories"][name]["voxelCount"] for row in known),
                waterloggedVoxels=sum(
                    row["categories"][name]["waterloggedVoxels"] for row in known
                ),
                columnDenominator=len(known),
            )
            for name in CATEGORIES
        },
    )


def summarize(document):
    rows = document["columns"]
    biomes, unmatched = {}, {}
    for row in rows:
        biomes.setdefault(row["biomeId"], []).append(row)
        for identifier, value in (row["unmatchedCover"] or {}).items():
            totals = unmatched.setdefault(identifier, dict(columns=0, voxels=0))
            totals["columns"] += 1
            totals["voxels"] += value["voxelCount"]
    return dict(
        counts=_counts(rows),
        byBiome={biome: _counts(biomes[biome]) for biome in sorted(biomes)},
        unmatchedCover=unmatched,
    )
