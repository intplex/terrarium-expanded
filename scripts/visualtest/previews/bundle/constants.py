"""Versioned primitive types, sample spacings and retained-grid limits."""

from __future__ import annotations

import re

from visualtest.runtime.files import SHA256 as SHA256

BOUND_KEYS = ("minX", "minZ", "maxXExclusive", "maxZExclusive")


SPACINGS = (1, 2, 4, 8, 16, 32, 64)


TYPES = {"int32": (4, "<i"), "uint32": (4, "<I"), "uint8": (1, "<B")}


REGISTRY_ID = re.compile(r"[a-z0-9_.-]+:[a-z0-9/._-]+\Z")


BASE_FIELDS = {
    "terrainY": "int32",
    "effectiveSolidTopY": "int32",
    "oceanMask": "uint8",
    "inlandWaterInterior": "uint8",
    "waterBodyKind": "uint8",
    "inlandWaterY": "int32",
    "mappedWaterSurfaceY": "int32",
    "waterDataComplete": "uint8",
    "inlandWaterEnabled": "uint8",
}


MAX_REGIONAL_SAMPLES = 16_777_216

# Native block columns are persisted and rendered tile by tile, never as one raster.
DENSE_GENERATION = "dense-block-columns-v1"
TILED_STORAGE = "tiled-block-columns-v1"
MAX_TILED_SAMPLES = 4096 * 512 * 512
