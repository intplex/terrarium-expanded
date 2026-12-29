"""Vectorized native categorical maps from retained biome and source-support planes."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from copy import deepcopy
from typing import Any

import numpy as np
from numpy.typing import NDArray

from visualtest.maps.biome_palette import VERSION as BIOME_PALETTE_VERSION
from visualtest.maps.biome_palette import biome_color
from visualtest.maps.biome_renderer import POLICY as BIOME_POLICY
from visualtest.maps.biome_renderer import TITLE as BIOME_TITLE
from visualtest.maps.quality_policy import CONVENTIONS, COVERAGE_STOPS

Arrays = Mapping[str, NDArray[Any]]
Metadata = Mapping[str, Mapping[str, Any]]
ByteArray = NDArray[np.uint8]
COVERAGE_CATEGORIES = tuple(stop["category"] for stop in COVERAGE_STOPS)


def _plane(arrays: Arrays, name: str) -> NDArray[Any]:
    values = np.asarray(arrays[name])
    if values.ndim != 2:
        raise ValueError(f"Tiled plane {name} must have two dimensions")
    return values


def _validity(arrays: Arrays, metadata: Metadata, name: str) -> NDArray[Any]:
    validity = metadata.get(name, {}).get("validity", "columnValid")
    if validity not in arrays:
        raise ValueError(f"Relief plane {name} requires retained {validity}")
    return _plane(arrays, validity)


def _observed(
    arrays: Arrays, metadata: Metadata, name: str, shape: tuple[int, ...]
) -> NDArray[np.bool_]:
    if name not in arrays:
        return np.zeros(shape, dtype=np.bool_)
    return _validity(arrays, metadata, name) == 1


def coverage_codes(arrays: Arrays, metadata: Metadata) -> ByteArray:
    """Match quality_policy._coverage_category using viewer dictionary codes 0..3."""
    columns = _plane(arrays, "columnValid")
    result = np.full(columns.shape, 2, dtype=np.uint8)
    base = (
        (columns == 1)
        & _observed(arrays, metadata, "terrainY", columns.shape)
        & _observed(arrays, metadata, "effectiveSolidTopY", columns.shape)
    )
    result[base] = 1
    if "inlandWaterEnabled" in arrays:
        enabled = _plane(arrays, "inlandWaterEnabled")
        observed = _observed(arrays, metadata, "inlandWaterEnabled", columns.shape)
        supported = np.ones(columns.shape, dtype=np.bool_)
        for name in (
            "waterDataComplete",
            "sourceWaterDataAvailable",
            "sourceWaterPixelKnown",
        ):
            supported &= _observed(arrays, metadata, name, columns.shape)
            if name in arrays:
                supported &= _plane(arrays, name) != 0
        result[base & observed & ((enabled == 0) | supported)] = 0
    result[columns == 2] = 3
    return result


def uncertainty_flags(
    arrays: Arrays, metadata: Metadata, status: NDArray[Any]
) -> NDArray[np.uint16]:
    """Preserve scalar mapped-water support flags, including inapplicable heads."""
    shape = _plane(arrays, "columnValid").shape
    flags = np.zeros(shape, dtype=np.uint16)

    def observed(name):
        return _observed(arrays, metadata, name, shape)

    def values(name):
        return (
            _plane(arrays, name) if name in arrays else np.zeros(shape, dtype=np.uint8)
        )

    def validity(name):
        return (
            _validity(arrays, metadata, name)
            if name in arrays
            else np.zeros(shape, dtype=np.uint8)
        )

    for name, bit in (
        ("effectiveSolidTopY", 1),
        ("oceanMask", 2),
        ("inlandWaterEnabled", 4),
        ("waterBodyKind", 512),
    ):
        flags |= np.where(observed(name), 0, bit).astype(np.uint16)
    flags |= np.where(validity("mappedWaterSurfaceY") == 0, 1024, 0).astype(np.uint16)
    enabled = ~observed("inlandWaterEnabled") | (values("inlandWaterEnabled") != 0)
    kind = values("waterBodyKind")
    inland = observed("waterBodyKind") & ((kind == 1) | (kind == 2))
    flags |= np.where(
        enabled & inland & (validity("inlandWaterY") == 0), 2048, 0
    ).astype(np.uint16)
    for name, missing, incomplete in (
        ("waterDataComplete", 8, 16),
        ("sourceWaterDataAvailable", 32, 64),
        ("sourceWaterPixelKnown", 128, 256),
    ):
        flags |= np.where(
            enabled,
            np.where(
                ~observed(name), missing, np.where(values(name) == 0, incomplete, 0)
            ),
            0,
        ).astype(np.uint16)
    flags |= np.where(status == 2, 4096, np.where(status == 3, 8192, 0)).astype(
        np.uint16
    )
    return flags


def _quality_rgba(
    arrays: Arrays, metadata: Metadata
) -> tuple[ByteArray, dict[str, Any], dict[str, Any]]:
    codes = coverage_codes(arrays, metadata)
    palette = np.asarray(
        [tuple(bytes.fromhex(stop["color"][1:])) + (255,) for stop in COVERAGE_STOPS],
        dtype=np.uint8,
    )
    counts = np.bincount(codes.ravel(), minlength=len(COVERAGE_CATEGORIES))
    disabled = 0
    if "inlandWaterEnabled" in arrays:
        disabled = int(
            np.count_nonzero(
                _observed(arrays, metadata, "inlandWaterEnabled", codes.shape)
                & (_plane(arrays, "inlandWaterEnabled") == 0)
            )
        )
    coverage = {
        "plannedSamples": int(codes.size),
        "validSamples": int(counts[0] + counts[1]),
        "supportValidSamples": int(counts[0]),
        "degradedSamples": int(counts[1]),
        "missingSamples": int(counts[2:].sum()),
        "categorySampleCounts": {
            category: int(counts[index])
            for index, category in enumerate(COVERAGE_CATEGORIES)
        },
        "inlandWaterDisabledSamples": disabled,
        "units": "retained samples",
    }
    legend = {
        "title": "Source coverage and recovery evidence",
        "paletteVersion": "source-quality-categorical-v1",
        "coverageSwatches": deepcopy(COVERAGE_STOPS),
        "conventions": deepcopy(CONVENTIONS),
    }
    return palette[codes], legend, coverage


def _biome_rgba(
    arrays: Arrays, metadata: Metadata
) -> tuple[ByteArray, dict[str, Any], dict[str, Any]]:
    if "biomeId" not in arrays:
        raise ValueError(
            "Surface biome source requires a stored biomeId plane. "
            "Create a new preview with --layers biomes."
        )
    identifiers = _plane(arrays, "biomeId")
    validity = _validity(arrays, metadata, "biomeId")
    dictionary = list(metadata["biomeId"]["dictionary"])
    colors = np.asarray(
        [tuple(bytes.fromhex(biome_color(name)[1:])) + (255,) for name in dictionary],
        dtype=np.uint8,
    ).reshape(len(dictionary), 4)
    valid = validity == 1
    rgba = np.zeros((*identifiers.shape, 4), dtype=np.uint8)
    rgba[valid] = colors[identifiers[valid]]
    indexes, quantities = np.unique(identifiers[valid], return_counts=True)
    counts: Counter[str] = Counter()
    for index, quantity in zip(indexes, quantities, strict=True):
        counts[dictionary[int(index)]] += int(quantity)
    applicable = int(np.count_nonzero(valid))
    inapplicable = int(np.count_nonzero(validity == 2))
    samples = int(identifiers.size)
    coverage = {
        "plannedSamples": samples,
        "validSamples": applicable,
        "missingSamples": samples - applicable - inapplicable,
        "inapplicableSamples": inapplicable,
        "units": "retained samples",
    }
    legend = {
        "title": BIOME_TITLE,
        "paletteVersion": BIOME_PALETTE_VERSION,
        "policy": BIOME_POLICY,
        "unknown": "transparent",
        "swatches": [
            {
                "id": name,
                "color": biome_color(name),
                "samples": counts[name],
                "fractionOfPlannedSamples": counts[name] / samples,
            }
            for name in sorted(dictionary)
        ],
    }
    return rgba, legend, coverage


def optional_rgba(
    name: str,
    arrays: Arrays,
    fields: Mapping[str, Mapping[str, Any]],
    settings: Mapping[str, Any],
    metadata: Metadata,
) -> tuple[ByteArray, dict[str, Any], dict[str, Any]]:
    """Render exact native categories; tiled overview composition belongs to the writer."""
    if name == "quality":
        return _quality_rgba(arrays, metadata)
    if name == "biomes":
        return _biome_rgba(arrays, metadata)
    raise ValueError(f"Unknown optional tiled layer: {name}")
