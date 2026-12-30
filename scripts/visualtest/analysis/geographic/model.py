"""Geographic coordinate conventions, validity checks and analysis limits."""

import math
from typing import TypeGuard

EARTH_RADIUS_METERS = 6_371_008.8


MAX_REFERENCE_BYTES = 32 * 1024 * 1024


MAX_REFERENCE_VERTICES = 200_000


MAX_COLUMNS = 512 * 512


LIMITS = [
    "Thresholds identify measured leads; legitimate cliffs and sea-level land exist.",
    "Mapped sea-level plateaus are not evidence of exact-zero raw elevation.",
    "Structure footprints are conservatively excluded, not classified block by block.",
    "A reference shoreline is supporting geography, not pixel-perfect ground truth.",
    "Source-reference sampling and generated-block extraction have different observation clocks.",
    "Reference polygons must be valid land topology; holes are not counted as offshore ocean.",
    "Columns within the uncertainty distance of the antimeridian remain uncertain; this local analysis does not wrap shoreline geometry.",
]


def _number(value) -> TypeGuard[int | float]:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def block_to_geo(x, z, zoom):
    """Production Web Mercator: integer block point with no half-pixel shift."""
    span = 256 * 2**zoom
    return x / span * 360, math.degrees(math.atan(math.sinh(-2 * math.pi * z / span)))


def _profile(bundle):
    return bundle["manifest"].get("world", {}).get("earth_profile", {})


def _known_ground(column):
    return _number(column.get("groundY")) and not column.get("unknownGround", False)
