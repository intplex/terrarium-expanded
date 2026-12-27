"""Publish comparison products with parent identity and attribution checks."""

from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from typing import Any

from visualtest.previews.bundle import digest, filesystem_path, tile_grid
from visualtest.runtime.publication import atomic_json

from .bundles import CATEGORICAL, NUMERIC, compatibility, read_comparison_bundle
from .engine import compare_bundles


def _parent(parent):
    return dict(
        id=parent.index["id"],
        root=str(parent.root),
        indexSha256=parent.index_sha256 or digest(parent.root / "preview.json"),
        tiles=parent.index["tiles"],
    )


def review_locations(parents, regions):
    """Link the largest directly stored-field component to original numeric rows."""
    locations = {}
    for name in NUMERIC + CATEGORICAL:
        if not regions.get(name):
            continue
        largest = regions[name][0]
        source_rows = {}
        for side, parent in zip(("before", "after"), parents):
            rows = []
            for tile in parent.tiles:
                if name not in tile.planes:
                    continue
                window = tile_grid(tile.receipt)[2]
                plane = tile.planes[name]
                mask = tile.planes[plane.metadata["validity"]]
                for row, start, stop in largest["rowSpans"]:
                    lo, hi = (
                        max(start, window["minColumn"]),
                        min(stop, window["maxColumnExclusive"]),
                    )
                    if window["minRow"] <= row < window["maxRowExclusive"] and lo < hi:
                        rows.append(
                            dict(
                                plane=dict(
                                    path=plane.path.relative_to(parent.root).as_posix(),
                                    sha256=plane.metadata["sha256"],
                                ),
                                validity=dict(
                                    path=mask.path.relative_to(parent.root).as_posix(),
                                    sha256=mask.metadata["sha256"],
                                ),
                                row=row - window["minRow"],
                                startColumn=lo - window["minColumn"],
                                endColumnExclusive=hi - window["minColumn"],
                                globalRow=row,
                                globalStartColumn=lo,
                                globalEndColumnExclusive=hi,
                                tileWidth=tile.receipt["grid"]["width"],
                                type=plane.metadata["type"],
                                units=plane.metadata["units"],
                                **(
                                    {"dictionary": plane.metadata["dictionary"]}
                                    if "dictionary" in plane.metadata
                                    else {}
                                ),
                            )
                        )
            source_rows[side] = sorted(
                rows,
                key=lambda record: (record["globalRow"], record["globalStartColumn"]),
            )
        locations[name] = dict(
            regionId=largest["id"], rowSpans=largest["rowSpans"], sourceRows=source_rows
        )
    return locations


def execute_compare(
    before: Path,
    after: Path,
    output: Path,
    *,
    allow_changes=(),
    require_controlled=False,
) -> int:
    """Publish a new comparison; return 0, invalid=1, incompatible/strict=2."""
    from visualtest.maps.comparison_report import write_comparison_products
    from visualtest.previews.identity import assess_identity

    before, after, output = (Path(path).resolve() for path in (before, after, output))
    if any(
        output == root or output.is_relative_to(root) or root.is_relative_to(output)
        for root in (before, after)
    ):
        raise ValueError("Comparison output must be separate from both parent bundles")
    filesystem_path(output).mkdir(parents=True, exist_ok=False)
    started = time.monotonic()
    result: dict[str, Any] = dict(
        schemaVersion=1,
        kind="preview-comparison",
        id="comparison-" + uuid.uuid4().hex,
        status="failed",
        classification=None,
        worldCreated=False,
        allowChanges=list(allow_changes),
    )
    try:
        parents = [read_comparison_bundle(root) for root in (before, after)]
        result["parents"] = dict(before=_parent(parents[0]), after=_parent(parents[1]))
        result["compatibility"] = dict(differences=compatibility(*parents))
        if result["compatibility"]["differences"]:
            result.update(
                status="incompatible", classification="incompatible", exitCode=2
            )
            return 2
        result["grid"] = parents[0].grid
        identity = assess_identity(*parents, allow_changes=allow_changes)
        result.update(identity=identity, classification=identity["classification"])
        if require_controlled and result["classification"] != "controlled":
            result.update(status="require-controlled-unmet", exitCode=2)
            return 2
        fields, planes, validity, regions = compare_bundles(*parents)
        result["reviewLocations"] = review_locations(parents, regions)
        result.update(
            fields=fields,
            regions=regions,
            conventions=dict(
                delta="after - before",
                numericDenominator="valid and applicable pairs only; missing and inapplicable excluded",
                percentile="nearest rank on absolute deltas, including unchanged valid pairs",
                regionConnectivity="four-connected changed retained samples across tile boundaries",
                regionRanking="sample count descending, absolute numeric peak descending, representative row then column ascending",
                regionId="field plus SHA-256 prefix of ordered global row spans; stable under reversal",
                bounds="half-open bounding retained cells, not measured continuous block coverage",
                water="production mapped surface candidates and eligible bands; no placed-fluid observations",
            ),
        )
        result["optionalFields"] = {
            name: {
                side: sum(name in tile.planes for tile in parent.tiles)
                for side, parent in zip(("before", "after"), parents)
            }
            for name in ("biomeId",)
        }
        result["products"] = write_comparison_products(
            output, result, result["grid"], planes, validity, regions
        )
        for side, parent in zip(("before", "after"), parents):
            if (
                digest(parent.root / "preview.json")
                != result["parents"][side]["indexSha256"]
            ):
                raise ValueError(
                    "Parent index changed during comparison; result is invalid"
                )
        result.update(status="complete", exitCode=0)
        return 0
    except Exception as error:
        result.update(status="failed", error=str(error), exitCode=1)
        raise
    finally:
        result["wallTimeSeconds"] = time.monotonic() - started
        atomic_json(output / "comparison.json", result)
        print(
            json.dumps(
                dict(
                    comparison=str(output / "comparison.json"),
                    classification=result["classification"],
                    status=result["status"],
                    exitCode=result.get("exitCode", 1),
                ),
                allow_nan=False,
            )
        )
