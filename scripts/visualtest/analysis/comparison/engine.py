"""Compare aligned numeric rows while retaining explicit missing validity."""

from __future__ import annotations

from .bundles import CATEGORICAL, NUMERIC, SUPPORT, compatibility
from .regions import changed_regions
from .rows import _point, _support, _water, iter_rows
from .statistics import _Accumulator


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
