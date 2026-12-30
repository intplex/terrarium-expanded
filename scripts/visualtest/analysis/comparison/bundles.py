"""Pin preview parents and require matching spatial and field policies."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from visualtest.previews.bundle import (
    VerifiedTile,
    bundle_path,
    digest,
    read_json,
    read_preview,
    read_regional_preview,
    verify_reference,
)

NUMERIC = ("terrainY", "effectiveSolidTopY", "mappedWaterSurfaceY", "inlandWaterY")


CATEGORICAL = ("oceanMask", "waterBodyKind", "biomeId")


SUPPORT = (
    "inlandWaterEnabled",
    "waterDataComplete",
    "sourceWaterDataAvailable",
    "sourceWaterPixelKnown",
)


@dataclass(frozen=True)
class ComparisonBundle:
    root: Path
    index: dict[str, Any]
    tiles: tuple[VerifiedTile, ...]
    grid: dict[str, Any]
    index_sha256: str | None = None


def read_comparison_bundle(root: Path) -> ComparisonBundle:
    root = Path(root).resolve(strict=True)
    path = bundle_path(root, "preview.json")
    pinned = digest(path)
    index = read_json(path)
    if index.get("kind") == "preview-regional":
        index, tiles = read_regional_preview(root)
        plan = read_json(verify_reference(root, index["plan"]))
        grid = dict(plan["globalGrid"])
        zoom = tiles[0].effective_settings()["zoom"] if tiles else plan.get("zoom")
    else:
        index, tile = read_preview(root)
        tiles = [tile]
        grid = {**tile.receipt["grid"], "blockBounds": tile.receipt["blockBounds"]}
        zoom = tile.effective_settings()["zoom"]
    bounds = grid["blockBounds"]
    grid.update(
        anchorX=bounds["minX"],
        anchorZ=bounds["minZ"],
        sampleRule="clamped-cell-centre-v1",
        rowOrder="z-south-x-east",
        zoom=zoom,
        projection="earth-web-mercator-v1",
    )
    if digest(path) != pinned:
        raise ValueError("Preview index changed while verifying comparison inputs")
    return ComparisonBundle(root, index, tuple(tiles), grid, pinned)


def compatibility(before: ComparisonBundle, after: ComparisonBundle) -> list[dict]:
    differences = []
    for key in (
        "projection",
        "zoom",
        "blockBounds",
        "anchorX",
        "anchorZ",
        "blocksPerPixel",
        "width",
        "height",
        "sampleRule",
        "rowOrder",
    ):
        left, right = before.grid.get(key), after.grid.get(key)
        if left != right or left is None:
            differences.append(
                dict(
                    path=f"grid.{key}",
                    before=left,
                    after=right,
                    reason="Spatial grids must match exactly",
                )
            )
    for name in NUMERIC + CATEGORICAL:
        policies = []
        for parent in (before, after):
            policies.append(
                {
                    json.dumps(
                        {
                            "type": tile.planes[name].metadata["type"],
                            "units": tile.planes[name].metadata["units"],
                            "codes": tile.planes[name].metadata.get("codes"),
                            "sampling": tile.receipt.get("biomeSampling")
                            if name == "biomeId"
                            else None,
                        },
                        sort_keys=True,
                    )
                    for tile in parent.tiles
                    if name in tile.planes
                }
            )
        if any(len(values) > 1 for values in policies) or (
            all(policies) and policies[0] != policies[1]
        ):
            differences.append(
                dict(
                    path=f"fields.{name}.policy",
                    before=[json.loads(v) for v in sorted(policies[0])],
                    after=[json.loads(v) for v in sorted(policies[1])],
                    reason="Field units or sampling policies differ",
                )
            )
    return differences
