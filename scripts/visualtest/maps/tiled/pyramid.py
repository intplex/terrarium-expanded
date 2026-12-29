"""Globally anchored block sums, updated by owner deltas without recursive votes."""

import math

import numpy as np

from visualtest.maps.water_policy import COAST_STOPS, TYPE_COLORS

from .policy import IMAGE_EDGE


def intersections(window, edge):
    x, y, width, height = window
    for row in range(y // edge, (y + height - 1) // edge + 1):
        for column in range(x // edge, (x + width - 1) // edge + 1):
            left, top = max(x, column * edge), max(y, row * edge)
            right, bottom = (
                min(x + width, (column + 1) * edge),
                min(y + height, (row + 1) * edge),
            )
            yield column, row, (left, top, right - left, bottom - top)


def dimensions(width, height, level):
    factor = 1 << level
    return (width + factor - 1) // factor, (height + factor - 1) // factor


def reduce_delta(x, y, values):
    height, width = values.shape[:2]
    padded = np.pad(
        values, ((y % 2, (y + height) % 2), (x % 2, (x + width) % 2), (0, 0))
    )
    ph, pw = padded.shape[:2]
    return (
        x // 2,
        y // 2,
        padded.reshape(ph // 2, 2, pw // 2, 2, values.shape[-1]).sum(axis=(1, 3)),
    )


def _add(store, kind, level, x, y, delta, width, height):
    grid_width, grid_height = dimensions(width, height, level)
    for column, row, (left, top, tw, th) in intersections(
        (x, y, delta.shape[1], delta.shape[0]), IMAGE_EDGE
    ):
        shape = (
            min(IMAGE_EDGE, grid_height - row * IMAGE_EDGE),
            min(IMAGE_EDGE, grid_width - column * IMAGE_EDGE),
            delta.shape[-1],
        )
        current = store.array(kind, level, column, row, shape)
        current[
            top - row * IMAGE_EDGE : top - row * IMAGE_EDGE + th,
            left - column * IMAGE_EDGE : left - column * IMAGE_EDGE + tw,
        ] += delta[top - y : top - y + th, left - x : left - x + tw]
        store.put_array(kind, level, column, row, current)


def update_owner(store, kind, window, values, width, height):
    """Replace a native owner's slice; propagate exact signed sums to ancestors."""
    if kind not in ("water", "coastline"):
        values = values.astype(np.int64)
        values[..., :3] *= values[..., 3:4]
    x, y, ow, oh = window
    # Keep one bounded owner delta so shared ancestors are updated only once.
    delta = np.empty((oh, ow, values.shape[-1]), dtype=np.int64)
    for column, row, (left, top, tw, th) in intersections(window, IMAGE_EDGE):
        shape = (
            min(IMAGE_EDGE, height - row * IMAGE_EDGE),
            min(IMAGE_EDGE, width - column * IMAGE_EDGE),
            values.shape[-1],
        )
        current = store.array(kind, 0, column, row, shape)
        target = current[
            top - row * IMAGE_EDGE : top - row * IMAGE_EDGE + th,
            left - column * IMAGE_EDGE : left - column * IMAGE_EDGE + tw,
        ]
        replacement = values[top - y : top - y + th, left - x : left - x + tw].astype(
            np.int64
        )
        delta[top - y : top - y + th, left - x : left - x + tw] = replacement - target
        target[:] = replacement
        store.put_array(kind, 0, column, row, current)
    px, py, level = x, y, 0
    while dimensions(width, height, level) != (1, 1):
        px, py, delta = reduce_delta(px, py, delta)
        level += 1
        _add(store, kind, level, px, py, delta, width, height)


def class_counts(classes):
    return np.stack([classes == code for code in range(4)], axis=-1).astype(np.uint8)


def tile_rgba(kind, level, column, row, values, width, height, sampled=False):
    factor = 1 << level
    x = (column * IMAGE_EDGE + np.arange(values.shape[1])) * factor
    y = (row * IMAGE_EDGE + np.arange(values.shape[0])) * factor
    area = (
        np.minimum(factor, height - y)[:, None] * np.minimum(factor, width - x)[None, :]
    )
    result = np.zeros((*values.shape[:2], 4), dtype=np.uint8)
    if kind in ("water", "coastline"):
        known = values.sum(axis=-1)
        denominator = known if sampled else area
        valid = (known > 0) & ((known == area) | sampled)
        wet = values[..., 1:].sum(axis=-1) * 2 > denominator
        codes = np.where(wet, np.argmax(values[..., 1:], axis=-1) + 1, 0)
        palette = (
            [TYPE_COLORS[key] for key in ("dry", "ocean", "LAKE", "RIVER")]
            if kind == "water"
            else [tuple(bytes.fromhex(value["color"][1:])) for value in COAST_STOPS]
            + [(0, 0, 0)] * 2
        )
        result[..., :3] = np.where(
            valid[..., None], np.asarray(palette, dtype=np.uint8)[codes], 0
        )
        result[..., 3] = np.where(valid, 255, 0)
    else:
        opacity = values[..., 3]
        known = opacity > 0
        result[..., :3] = np.where(
            known[..., None],
            np.floor(values[..., :3] / np.maximum(opacity[..., None], 1) + 0.5),
            0,
        ).astype(np.uint8)
        if sampled and level:
            alpha = (
                np.floor(opacity / np.maximum(values[..., 4], 1) + 0.5)
                if values.shape[-1] > 4
                else np.where(known, 255, 0)
            )
        else:
            alpha = np.floor(opacity / area + 0.5)
        result[..., 3] = np.minimum(alpha, 255).astype(np.uint8)
    return result


def maximum_level(width, height):
    return math.ceil(math.log2(max(width, height))) if max(width, height) > 1 else 0
