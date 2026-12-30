"""Four-connected changed samples with deterministic cross-tile region IDs."""

from __future__ import annotations

import hashlib
import json

from .rows import _point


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
