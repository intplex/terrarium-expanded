"""Offline, coordinate-aligned comparisons of immutable verified previews.

Parents are streamed in global row spans, independently of tile partitioning.
Only derived planes are retained in memory (compact arrays); no producer runs.
"""

from __future__ import annotations

from array import array
from collections import Counter
from dataclasses import dataclass
import hashlib
from itertools import islice
import json
import math
from pathlib import Path
import time
import uuid
from typing import Any


from preview import atomic_json
from preview_bundle import (
    VerifiedTile,
    bundle_path,
    digest,
    filesystem_path,
    read_json,
    read_preview,
    read_regional_preview,
    tile_grid,
    verify_reference,
)
from relief import mapped_water_decision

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


def _tile_rows(tile, names):
    width = tile.receipt["grid"]["width"]
    window = tile_grid(tile.receipt)[2]
    fields = {name: tile.planes[name] for name in names if name in tile.planes}
    wanted = set(fields) | {plane.metadata["validity"] for plane in fields.values()}
    streams = {name: iter(tile.planes[name].iter_values()) for name in wanted}
    for row in range(window["minRow"], window["maxRowExclusive"]):
        values = {name: list(islice(stream, width)) for name, stream in streams.items()}
        if any(len(value) != width for value in values.values()):
            raise ValueError("Truncated numeric row during comparison")
        result = {}
        for name, plane in fields.items():
            data, codes = values[name], values[plane.metadata["validity"]]
            dictionary = plane.metadata.get("dictionary")
            if dictionary is not None:
                data = [
                    dictionary[value] if code == 1 else None
                    for value, code in zip(data, codes)
                ]
            elif name == "waterBodyKind":
                data = [
                    plane.metadata["codes"][str(value)] if code == 1 else None
                    for value, code in zip(data, codes)
                ]
            elif name == "oceanMask":
                data = ["ocean" if value else "land" for value in data]
            result[name] = data, codes
        yield row, window["minColumn"], result
    # Exhaust each iterator to perform its final CRC/hash/length checks.
    for stream in streams.values():
        if next(stream, None) is not None:
            raise ValueError("Unexpected extra numeric samples")


def iter_rows(parent: ComparisonBundle, names):
    """Yield one bounded global row, with holes explicit and no resampling."""
    pending = sorted(
        parent.tiles,
        key=lambda tile: (
            tile_grid(tile.receipt)[2]["minRow"],
            tile_grid(tile.receipt)[2]["minColumn"],
        ),
    )
    active, position = [], 0
    width = parent.grid["width"]
    for row in range(parent.grid["height"]):
        while (
            position < len(pending)
            and tile_grid(pending[position].receipt)[2]["minRow"] == row
        ):
            tile = pending[position]
            active.append(
                (_tile_rows(tile, names), tile_grid(tile.receipt)[2]["maxRowExclusive"])
            )
            position += 1
        result = {name: ([None] * width, bytearray(width)) for name in names}
        occupied = bytearray(width)
        for stream, _ in active:
            actual_row, column, fields = next(stream)
            if actual_row != row:
                raise ValueError("Numeric rows are out of global order")
            length = len(next(iter(fields.values()))[0]) if fields else 0
            if any(occupied[column : column + length]):
                raise ValueError("Comparison tiles overlap")
            occupied[column : column + length] = bytes([1]) * length
            for name, (values, codes) in fields.items():
                result[name][0][column : column + length] = values
                result[name][1][column : column + length] = bytes(codes)
        yield result
        remaining = []
        for stream, end in active:
            if end == row + 1:
                if next(stream, None) is not None:
                    raise ValueError("Tile exceeded its declared row span")
            else:
                remaining.append((stream, end))
        active = remaining


def _point(grid, column, row):
    bounds, spacing = grid["blockBounds"], grid["blocksPerPixel"]
    return dict(
        column=column,
        row=row,
        x=min(
            bounds["maxXExclusive"] - 1,
            bounds["minX"] + column * spacing + spacing // 2,
        ),
        z=min(
            bounds["maxZExclusive"] - 1, bounds["minZ"] + row * spacing + spacing // 2
        ),
    )


def _water(row, column, settings):
    def get(name):
        values, codes = row[name]
        return values[column] if codes[column] == 1 else None

    # Base support must be known before classifying an observed dry column.
    if any(
        row[name][1][column] == 0
        for name in (
            "effectiveSolidTopY",
            "oceanMask",
            "inlandWaterEnabled",
            "waterBodyKind",
            "mappedWaterSurfaceY",
        )
    ):
        return None, None, None
    enabled, kind = get("inlandWaterEnabled"), get("waterBodyKind")
    if enabled and kind in ("LAKE", "RIVER") and row["inlandWaterY"][1][column] == 0:
        return None, None, None
    decision = mapped_water_decision(
        get("effectiveSolidTopY"),
        None if get("oceanMask") is None else get("oceanMask") == "ocean",
        get("inlandWaterInterior"),
        {"NONE": 0, "LAKE": 1, "RIVER": 2}.get(kind or ""),
        get("inlandWaterY"),
        get("mappedWaterSurfaceY"),
        settings["sea_level"],
        settings["min_y"],
        settings["min_y"] + settings["height"],
        inland_enabled=enabled,
    )
    if decision.status not in (
        "dry",
        "eligible",
        "ineligible-band",
        "out-of-build-range",
    ):
        return None, None, None
    presence = "wet" if decision.eligible_surface is not None else "dry"
    return presence, decision.eligible_surface, decision.eligible_inland_surface


def _support(row, column):
    if row["terrainY"][1][column] != 1:
        return "unobserved"
    enabled, codes = row["inlandWaterEnabled"]
    if codes[column] == 1 and enabled[column] == 0:
        return "disabled"
    if any(row[name][1][column] != 1 for name in SUPPORT):
        return "unknown"
    return (
        "degraded"
        if any(row[name][0][column] == 0 for name in SUPPORT[1:])
        else "supported"
    )


class _Accumulator:
    def __init__(self, name, numeric):
        self.name, self.numeric = name, numeric
        self.values = array("q" if numeric else "I")
        self.validity = bytearray()
        self.dictionary, self.lookup, self.unchanged = [], {}, set()
        self.counts = Counter()
        self.coverage = Counter()
        self.support = Counter()
        self.pairs = self.changed = self.total = self.absolute = 0
        self.minimum = self.maximum = self.peak = None

    def add(self, before, after, left, right, point):
        self.coverage.update(
            beforeMissing=int(left == 0),
            afterMissing=int(right == 0),
            bothMissing=int(left == 0 and right == 0),
            recovered=int(left == 0 and right == 1),
            lost=int(left == 1 and right == 0),
            beforeInapplicable=int(left == 2),
            afterInapplicable=int(right == 2),
        )
        valid = left == right == 1
        self.validity.append(1 if valid else 0 if 0 in (left, right) else 2)
        if not valid:
            self.values.append(0)
            return
        self.pairs += 1
        self.changed += before != after
        if self.numeric:
            value = after - before
            self.total += value
            self.absolute += abs(value)
            self.counts[abs(value)] += 1
            located = dict(value=value, **point)
            if self.minimum is None or value < self.minimum["value"]:
                self.minimum = located
            if self.maximum is None or value > self.maximum["value"]:
                self.maximum = located
            if self.peak is None or abs(value) > abs(self.peak["value"]):
                self.peak = located
        else:
            transition = (before, after)
            self.counts[transition] += 1
            if transition not in self.lookup:
                self.lookup[transition] = len(self.dictionary)
                self.dictionary.append(f"{before} → {after}")
            value = self.lookup[transition]
            if before == after:
                self.unchanged.add(value)
        self.values.append(value)

    def summary(self):
        planned = len(self.values)
        result: dict[str, Any] = dict(
            plannedSamples=planned,
            validPairs=self.pairs,
            changedSamples=self.changed,
            unchangedSamples=self.pairs - self.changed,
            excludedSamples=planned - self.pairs,
            changeFraction=self.changed / self.pairs if self.pairs else None,
            coverage=dict(self.coverage),
            pairedSourceSupport=dict(self.support),
        )
        if self.numeric:
            percentiles, cumulative = {}, 0
            for value, count in sorted(self.counts.items()):
                cumulative += count
                for percent in (50, 90, 95, 99):
                    if cumulative >= math.ceil(self.pairs * percent / 100):
                        percentiles.setdefault(f"p{percent}", value)
            result.update(
                signedMean=self.total / self.pairs if self.pairs else None,
                meanAbsoluteChange=self.absolute / self.pairs if self.pairs else None,
                absolutePercentiles={
                    f"p{p}": percentiles.get(f"p{p}") for p in (50, 90, 95, 99)
                },
                minimum=self.minimum,
                maximum=self.maximum,
                peak=self.peak,
            )
        else:
            result["transitions"] = [
                dict(before=a, after=b, count=count)
                for (a, b), count in sorted(self.counts.items())
            ]
            for name, a, b in (
                ("newWater", "dry", "wet"),
                ("lostWater", "wet", "dry"),
                ("newOcean", "land", "ocean"),
                ("lostOcean", "ocean", "land"),
            ):
                if (self.name == "waterPresence" and "Water" in name) or (
                    self.name == "oceanMask" and "Ocean" in name
                ):
                    result[name] = self.counts[(a, b)]
            if sum(self.counts.values()) != self.pairs:
                raise ValueError("Transition totals do not match valid pairs")
        if (
            result["unchangedSamples"] + self.changed + result["excludedSamples"]
            != planned
        ):
            raise ValueError("Comparison denominators do not balance")
        return result


def changed_regions(name, plane, validity, grid):
    """Four-connected run union, ranked by size, peak magnitude, then row/X."""
    width, height = grid["width"], grid["height"]
    values, numeric = plane["values"], plane["kind"] == "numeric"
    unchanged = set(plane.get("unchangedCodes", ()))
    roots, runs, previous = [], [], []

    def find(index):
        while roots[index] != index:
            roots[index] = roots[roots[index]]
            index = roots[index]
        return index

    for row in range(height):
        current, column = [], 0
        while column < width:
            i = row * width + column
            changed = validity[i] == 1 and (
                values[i] != 0 if numeric else values[i] not in unchanged
            )
            if not changed:
                column += 1
                continue
            start = column
            while column < width:
                i = row * width + column
                if validity[i] != 1 or (
                    values[i] == 0 if numeric else values[i] in unchanged
                ):
                    break
                column += 1
            identifier = len(roots)
            roots.append(identifier)
            runs.append([row, start, column])
            current.append(identifier)
        cursor = 0
        for identifier in current:
            _, lo, hi = runs[identifier]
            while cursor < len(previous) and runs[previous[cursor]][2] <= lo:
                cursor += 1
            for previous_index in range(cursor, len(previous)):
                other = previous[previous_index]
                if runs[other][1] >= hi:
                    break
                a, b = find(identifier), find(other)
                roots[max(a, b)] = min(a, b)
        previous = current
    grouped = {}
    for identifier, span in enumerate(runs):
        grouped.setdefault(find(identifier), []).append(span)
    regions, bounds, spacing = [], grid["blockBounds"], grid["blocksPerPixel"]
    for spans in grouped.values():
        mincol = min(span[1] for span in spans)
        maxcol = max(span[2] for span in spans)
        minrow, maxrow = spans[0][0], spans[-1][0] + 1
        representative = _point(grid, spans[0][1], spans[0][0])
        peak = None
        for row, lo, hi in spans:
            for column in range(lo, hi):
                value = values[row * width + column]
                if peak is None or (numeric and abs(value) > abs(peak["value"])):
                    peak = dict(
                        value=value if numeric else plane["dictionary"][value],
                        **_point(grid, column, row),
                    )
        fingerprint = hashlib.sha256(
            json.dumps([name, spans], separators=(",", ":")).encode()
        ).hexdigest()[:16]
        regions.append(
            dict(
                id=f"{name}-{fingerprint}",
                samples=sum(hi - lo for _, lo, hi in spans),
                sampleWindow=[mincol, minrow, maxcol - mincol, maxrow - minrow],
                blockBounds=dict(
                    minX=bounds["minX"] + mincol * spacing,
                    minZ=bounds["minZ"] + minrow * spacing,
                    maxXExclusive=min(
                        bounds["maxXExclusive"], bounds["minX"] + maxcol * spacing
                    ),
                    maxZExclusive=min(
                        bounds["maxZExclusive"], bounds["minZ"] + maxrow * spacing
                    ),
                ),
                peak=peak,
                representative=representative,
                rowSpans=spans,
            )
        )
    regions.sort(
        key=lambda region: (
            -region["samples"],
            -abs(region["peak"]["value"]) if numeric else 0,
            region["representative"]["row"],
            region["representative"]["column"],
        )
    )
    for rank, region in enumerate(regions, 1):
        region["rank"] = rank
    return regions


def compare_bundles(before, after):
    blocking = compatibility(before, after)
    if blocking:
        raise ValueError(f"Incompatible preview grids: {blocking}")
    optional = {
        name
        for name in CATEGORICAL
        if any(name in tile.planes for tile in before.tiles)
        and any(name in tile.planes for tile in after.tiles)
    }
    names = (
        tuple(NUMERIC)
        + tuple(name for name in CATEGORICAL if name in optional)
        + ("inlandWaterInterior",)
        + SUPPORT
    )
    outputs = (
        tuple(NUMERIC)
        + tuple(name for name in CATEGORICAL if name in optional)
        + ("waterPresence", "coverage", "sourceSupport")
    )
    accumulators = {name: _Accumulator(name, name in NUMERIC) for name in outputs}
    # Water helpers need ocean/kind even for an entirely unobserved regional side.
    names = tuple(dict.fromkeys(names + ("oceanMask", "waterBodyKind")))
    for row_number, (left, right) in enumerate(
        zip(iter_rows(before, names), iter_rows(after, names), strict=True)
    ):
        for column in range(before.grid["width"]):
            point = _point(before.grid, column, row_number)
            support = (_support(left, column), _support(right, column))
            waters = [
                (
                    _water(row, column, parent.tiles[0].settings)
                    if parent.tiles
                    else (None, None, None)
                )
                for row, parent in ((left, before), (right, after))
            ]
            for name, acc in accumulators.items():
                if name == "coverage":
                    values = [
                        (
                            {0: "missing", 1: "valid", 2: "inapplicable"}[
                                row["terrainY"][1][column]
                            ],
                            1,
                        )
                        for row in (left, right)
                    ]
                elif name == "sourceSupport":
                    values = [(value, 1) for value in support]
                elif name == "waterPresence":
                    values = [(water[0], int(water[0] is not None)) for water in waters]
                elif name in ("mappedWaterSurfaceY", "inlandWaterY"):
                    offset = 1 if name == "mappedWaterSurfaceY" else 2
                    values = [
                        (
                            water[offset],
                            1
                            if water[offset] is not None
                            else 0
                            if row[name][1][column] == 0 or water[0] is None
                            else 2,
                        )
                        for row, water in zip((left, right), waters)
                    ]
                else:
                    values = [
                        (row[name][0][column], row[name][1][column])
                        for row in (left, right)
                    ]
                acc.add(values[0][0], values[1][0], values[0][1], values[1][1], point)
                if values[0][1] == values[1][1] == 1:
                    acc.support.update(
                        {f"before.{support[0]}": 1, f"after.{support[1]}": 1}
                    )
    fields, planes, validity, regions = {}, {}, {}, {}
    for name, acc in accumulators.items():
        fields[name] = acc.summary()
        planes[name] = dict(
            values=acc.values,
            kind="numeric" if acc.numeric else "categorical",
            units="block-y-delta" if acc.numeric else "transition-index",
        )
        if not acc.numeric:
            planes[name].update(
                dictionary=acc.dictionary, unchangedCodes=sorted(acc.unchanged)
            )
        validity[name] = acc.validity
        regions[name] = changed_regions(name, planes[name], acc.validity, before.grid)
        if sum(region["samples"] for region in regions[name]) != acc.changed:
            raise ValueError(f"Changed-region totals disagree for {name}")
    return fields, planes, validity, regions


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
    from comparison_report import write_comparison_products
    from preview_identity import assess_identity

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
