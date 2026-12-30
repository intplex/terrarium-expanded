"""Frozen random block selection is independent of display zoom and worker order."""

import math
import re
from collections import Counter

RANDOM_BLOCK_SAMPLING = "world-coordinate-chunk-bernoulli-v1"


def sample_percent(value):
    if (
        type(value) not in (int, float)
        or not math.isfinite(value)
        or not 0 < value <= 100
    ):
        raise ValueError(
            "sample-percent must be finite and greater than zero, at most 100"
        )
    return float(value)


def selection_options(percent, seed):
    percent = sample_percent(percent)
    if (
        not isinstance(seed, str)
        or re.fullmatch(r"-?\d+", seed) is None
        or not -(1 << 63) <= int(seed) < (1 << 63)
    ):
        raise ValueError("Sampling seed must be a signed decimal 64-bit integer string")
    return {"samplePercent": percent, "samplingSeed": seed}


def _chunk_lengths(start, stop):
    first, last = start // 16, (stop - 1) // 16
    if first == last:
        return Counter({stop - start: 1})
    lengths = Counter(((first + 1) * 16 - start, stop - last * 16))
    if last - first > 1:
        lengths[16] += last - first - 1
    return lengths


def expected_chunk_visits(bounds, percent):
    """Bernoulli selection skips only chunks with no selected owned columns."""
    percent = sample_percent(percent)
    columns = _chunk_lengths(bounds["minX"], bounds["maxXExclusive"])
    rows = _chunk_lengths(bounds["minZ"], bounds["maxZExclusive"])
    if percent == 100:
        return float(sum(columns.values()) * sum(rows.values()))
    logarithm = math.log1p(-percent / 100)
    return sum(
        count_x * count_z * -math.expm1(width * height * logarithm)
        for width, count_x in columns.items()
        for height, count_z in rows.items()
    )
