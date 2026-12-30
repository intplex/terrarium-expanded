"""Vectorized native model fields shared by maps and compressed inspection packs."""

from dataclasses import dataclass
from typing import Any

import numpy as np

from .optional_layers import coverage_codes

STATUS = [
    "unobserved",
    "dry",
    "missing-candidate",
    "inconsistent-candidate",
    "out-of-build-range",
    "ineligible-band",
    "eligible",
]
KINDS = ["dry", "ocean", "lake", "river", "ocean+inland"]


@dataclass
class DenseFields:
    fields: dict[str, Any]
    classes: np.ndarray
    heads: np.ndarray
    ocean_heads: np.ndarray
    ground: np.ndarray
    status: np.ndarray


def numeric_fields(arrays, settings, metadata):
    shape = arrays["columnValid"].shape
    missing = np.zeros(shape, dtype=np.uint8)
    fields = {}
    for name, details in metadata.items():
        if (
            name == "columnValid"
            or name.endswith("Valid")
            or details.get("role") == "validity"
        ):
            continue
        validity = arrays.get(details.get("validity", "columnValid"), missing)
        fields[name] = {
            **{
                key: details[key]
                for key in ("dictionary", "codes", "units")
                if key in details
            },
            "values": np.where(validity == 1, arrays[name], 0),
            "validity": validity,
        }

    def values(name):
        return fields.get(name, {}).get("values", missing)

    def valid(name):
        return fields.get(name, {}).get("validity", missing) == 1

    bed, ocean, kind = (
        values("effectiveSolidTopY"),
        values("oceanMask"),
        values("waterBodyKind"),
    )
    inland, stored = values("inlandWaterY"), values("mappedWaterSurfaceY")
    observed = valid("effectiveSolidTopY") & valid("oceanMask")
    enabled = valid("inlandWaterEnabled") & (values("inlandWaterEnabled") == 1)
    has_ocean = (
        valid("effectiveSolidTopY")
        & valid("oceanMask")
        & (ocean == 1)
        & (bed < settings["sea_level"] - 1)
    )
    has_inland = (
        enabled
        & valid("waterBodyKind")
        & ((kind == 1) | (kind == 2))
        & valid("inlandWaterY")
    )
    sea, minimum, maximum = (
        settings["sea_level"] - 1,
        settings["min_y"],
        settings["min_y"] + settings["height"],
    )
    absent = np.iinfo(np.int64).min
    combined = np.maximum(
        np.where(has_ocean, sea, absent), np.where(has_inland, inland, absent)
    )
    has_combined = observed & (has_ocean | has_inland)
    ocean_eligible = has_ocean & (minimum <= sea) & (sea < maximum)
    inland_eligible = (
        has_inland
        & valid("effectiveSolidTopY")
        & (bed >= minimum)
        & (bed < maximum)
        & (inland >= minimum)
        & (inland < maximum)
        & (bed < inland)
    )
    stored_valid = valid("mappedWaterSurfaceY")
    status = np.zeros(shape, dtype=np.uint8)
    status[observed & ~stored_valid & ~has_combined] = 1
    status[observed & ~stored_valid & has_combined] = 2
    status[observed & stored_valid] = 3
    consistent = observed & stored_valid & has_combined & (stored == combined)
    in_range = (stored >= minimum) & (stored < maximum)
    eligible_band = (ocean_eligible & (stored == sea)) | (
        inland_eligible & (stored == inland)
    )
    status[consistent & ~in_range] = 4
    status[consistent & in_range & ~eligible_band] = 5
    eligible = consistent & in_range & eligible_band
    status[eligible] = 6
    unresolved = (status == 0) | (status == 2) | (status == 3)
    head_validity = np.where(eligible, 1, np.where(unresolved, 0, 2)).astype(np.uint8)
    classes = np.full(shape, 255, dtype=np.uint8)
    classes[observed & ~unresolved] = 0
    classes[eligible] = np.where(
        ocean_eligible[eligible] & (stored[eligible] == sea),
        1,
        np.where(kind[eligible] == 1, 2, 3),
    )
    heads = np.where(eligible, stored, 0)
    fields["displayedWaterSurfaceY"] = dict(
        values=heads, validity=head_validity, units="block-y"
    )
    fields["mappedDepth"] = dict(
        values=np.where(eligible, stored.astype(np.int64) - bed.astype(np.int64), 0),
        validity=head_validity,
        units="blocks",
    )
    fields["mappedWaterType"] = dict(
        values=np.where(classes == 255, 0, classes),
        validity=(classes != 255).astype(np.uint8),
        dictionary=KINDS,
    )
    fields["mappedWaterStatus"] = dict(
        values=status, validity=np.ones(shape, dtype=np.uint8), dictionary=STATUS
    )
    fields["sourceSupport"] = dict(
        values=coverage_codes(arrays, metadata),
        validity=np.ones(shape, dtype=np.uint8),
        dictionary=["valid", "degraded", "unavailable", "outside-coverage"],
    )
    ground = np.where(valid("effectiveSolidTopY"), bed, np.nan)
    return DenseFields(
        fields,
        classes,
        np.where(eligible, stored, np.nan),
        np.where(ocean_eligible, sea, np.nan),
        ground,
        status,
    )
