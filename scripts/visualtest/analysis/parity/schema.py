"""Versioned fields and exact JSON encoding for parity evidence."""

from __future__ import annotations

import json

FIELDS = (
    "terrainY",
    "effectiveSolidTopY",
    "oceanMask",
    "waterBodyKind",
    "inlandWaterInterior",
    "inlandWaterY",
    "mappedWaterSurfaceY",
)


HEIGHTS = {"terrainY", "effectiveSolidTopY", "inlandWaterY", "mappedWaterSurfaceY"}


NULLABLE = {"inlandWaterY", "mappedWaterSurfaceY"}


BOOLEAN = {"oceanMask", "inlandWaterInterior"}


SUPPORT = ("waterDataComplete", "inlandWaterEnabled")


SOURCE_POLICIES = {"production-source-reference-v11"}


COLUMN_POLICIES = {"generated-columns-v2"}


MAX_COLUMNS = 512 * 512


def _encoded(value):
    return json.dumps(value, separators=(",", ":"), allow_nan=False)
