"""Render verified owner slices with the same relief and area rules as the viewer."""

import numpy as np

from .coverage import biome_legend
from .fields import numeric_fields
from .native import HeightSource, Owner, rectangle_for
from .pyramid import class_counts, reduce_delta
from .render import render_native


class WindowSource(HeightSource):
    """Keep parent coordinates for relief, including neighbors outside the crop."""

    def __init__(self, source, percent):
        super().__init__(source.grid)
        self.source = source
        self.plan = dict(
            samplePercent=percent, renderOptions=dict(uncertaintyOverlay=False)
        )
        self.owners = {
            item["id"]: Owner(
                item["id"],
                rectangle_for(item["sampleWindow"]),
                item["reference"],
                item["tile"],
            )
            for item in source.verified_owners()
        }

    def at(self, column, row):
        return self.owners.get(self.source.owner_id_at(column, row))

    def plane(self, owner, name):
        _, _, width, height = owner.window
        return owner.tile.planes[name].read_array().reshape(height, width)

    def pieces(self, bounds):
        """Slice before color calculations. Halo-only owners supply no pixels."""
        grid = self.source.grid
        x0, z0 = bounds["minX"] - grid["anchorX"], bounds["minZ"] - grid["anchorZ"]
        x1, z1 = (
            bounds["maxXExclusive"] - grid["anchorX"],
            bounds["maxZExclusive"] - grid["anchorZ"],
        )
        for owner in self.owners.values():
            x, z, w, h = owner.window
            left, top = max(x, x0), max(z, z0)
            right, bottom = min(x + w, x1), min(z + h, z1)
            if left >= right or top >= bottom:
                continue
            arrays = {
                name: self.plane(owner, name)[
                    top - z : bottom - z, left - x : right - x
                ]
                for name in owner.tile.planes
            }
            piece = Owner(
                owner.id,
                (left, top, right - left, bottom - top),
                owner.record,
                owner.tile,
            )
            yield piece, arrays, left - x0, top - z0


def _accumulate(result, x, z, level, image, classes):
    if level == 0:
        h, w = image.shape[:2]
        result[z : z + h, x : x + w] = image
        return
    if classes is not None:
        values = class_counts(classes)
    else:
        values = image.astype(np.uint32)
        values[..., :3] *= values[..., 3:4]
    # Sum original contributions. An arbitrary crop can split any parent pyramid cell.
    for _ in range(level):
        x, z, values = reduce_delta(x, z, values)
    h, w = values.shape[:2]
    result[z : z + h, x : x + w] += values.astype(result.dtype, copy=False)


def render_window(source, bounds, grid, names, percent):
    native = WindowSource(source, percent)
    level = grid["blocksPerPixel"].bit_length() - 1
    # Even a fully opaque 64x64 footprint fits in uint32 (255 * 255 * 4096).
    shape = (grid["height"], grid["width"], 4)
    sums = {
        name: np.zeros(shape, dtype=np.uint32 if level else np.uint8) for name in names
    }
    legends, swatches = {}, []
    painted = dict.fromkeys(names, 0)
    counts = np.zeros(3, dtype=np.int64)
    degraded = 0
    planned = (bounds["maxXExclusive"] - bounds["minX"]) * (
        bounds["maxZExclusive"] - bounds["minZ"]
    )
    for owner, arrays, x, z in native.pieces(bounds):
        counts += np.bincount(arrays["columnValid"].ravel(), minlength=3)
        metadata = {name: plane.metadata for name, plane in owner.tile.planes.items()}
        data = numeric_fields(arrays, owner.tile.effective_settings(), metadata)
        degraded += int(np.count_nonzero(data.fields["sourceSupport"]["values"] == 1))
        rgba, legends, classes, _ = render_native(native, owner, arrays, data, names)
        if "biomes" in legends:
            swatches.append(dict(biomeSwatches=legends["biomes"]["swatches"]))
        for name in names:
            painted[name] += int(np.count_nonzero(rgba[name][..., 3]))
            _accumulate(sums[name], x, z, level, rgba[name], classes.get(name))
    if not legends:
        raise ValueError("No completed tiles overlap the requested rectangle")
    if swatches:
        legends["biomes"] = biome_legend(legends["biomes"], swatches, planned)
    coverage = dict(
        plannedColumns=planned,
        validColumns=int(counts[1]),
        degradedColumns=degraded,
        unobservedColumns=int(counts[0]),
        outsideEarthColumns=int(counts[2]),
        unfinishedColumns=planned - int(counts.sum()),
    )
    # Include relief neighbors in the evidence, but never in the column counts.
    references = {key: owner.record["sha256"] for key, owner in native.owners.items()}
    return sums, legends, painted, coverage, references
