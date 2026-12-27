"""Water-layer coverage, sample status, pixels and exact legends."""

from __future__ import annotations

from collections import Counter

from visualtest.maps.relief import (
    HEIGHT_VERSION,
    WATER_STOPS,
    WATER_VERSION,
    height_color,
    water_color,
)
from visualtest.maps.water_policy import (
    COAST_STOPS,
    CONVENTIONS,
    TYPE_COLORS,
    TYPE_STOPS,
    UNCERTAINTY_COLOR,
    UNCERTAINTY_FLAGS,
    _range,
)


def water_statuses(layer, raster, decisions, types, heads, depths):
    statuses = []
    for i, decision in enumerate(decisions):
        if layer == "coastline":
            status = "valid" if raster.ocean_mask[i] is not None else "unobserved"
        elif layer == "water":
            status = "valid" if types[i] != "unresolved" else "unobserved"
        elif layer == "bathymetry":
            status = (
                "valid"
                if depths[i] is not None
                else (
                    "unobserved"
                    if raster.heights[i] is None or raster.ocean_mask[i] is None
                    else "inapplicable"
                )
            )
        elif heads[i] is not None:
            status = "valid"
        else:
            missing = (
                raster.heights[i] is None
                or raster.ocean_mask[i] is None
                or raster.inland_water_enabled[i] is None
                or raster.water_body_kind[i] is None
                or raster.validity["mappedWaterSurfaceY"][i] == 0
                or decision.status == "missing-candidate"
                or (
                    raster.inland_water_enabled[i] == 1
                    and raster.water_body_kind[i] in (1, 2)
                    and raster.validity["inlandWaterY"][i] == 0
                )
            )
            status = "unobserved" if missing else "inapplicable"
        statuses.append(status)
    return statuses


def water_coverage(
    raster,
    decisions,
    heads,
    ocean_heads,
    depths,
    uncertainty,
    model_types,
    types,
    east,
    south,
    statuses,
    applicable,
    minimum,
    maximum,
):
    planned = raster.width * raster.height

    def counts(values):
        counted = Counter(values)
        return {kind: counted[kind] for kind in TYPE_COLORS}

    return {
        "plannedSamples": planned,
        "validSamples": applicable,
        "missingSamples": planned - applicable,
        "unobservedSamples": statuses.count("unobserved"),
        "inapplicableSamples": statuses.count("inapplicable"),
        "waterDecisionStatusSampleCounts": dict(
            Counter(decision.status for decision in decisions)
        ),
        "uncertainSamples": sum(bool(flags) for flags in uncertainty),
        "waterTypeSampleCounts": counts(types),
        "modelWaterTypeSampleCounts": counts(model_types),
        "waterBodyKindSampleCounts": {
            label: raster.water_body_kind.count(code)
            for code, label in (
                (0, "NONE"),
                (1, "LAKE"),
                (2, "RIVER"),
                (None, "unobserved"),
            )
        },
        "oceanClassifiedSamples": raster.ocean_mask.count(1),
        "nonOceanClassifiedSamples": raster.ocean_mask.count(0),
        "oceanClassificationMissingSamples": raster.ocean_mask.count(None),
        "oceanClassifiedWithoutEligibleWaterBandSamples": sum(
            mask == 1 and head is None for mask, head in zip(raster.ocean_mask, heads)
        ),
        "oceanClassifiedWithoutEligibleOceanBandSamples": sum(
            mask == 1 and head is None
            for mask, head in zip(raster.ocean_mask, ocean_heads)
        ),
        "oceanAndInlandInteriorSamples": sum(
            mask == 1 and interior == 1
            for mask, interior in zip(raster.ocean_mask, raster.inland_water_interior)
        ),
        "oceanAndInlandKindSamples": sum(
            mask == 1 and kind in (1, 2)
            for mask, kind in zip(raster.ocean_mask, raster.water_body_kind)
        ),
        "interiorWithoutResolvedInlandHeadSamples": sum(
            interior == 1 and head is None
            for interior, head in zip(
                raster.inland_water_interior, raster.inland_water_heights
            )
        ),
        "inlandHeadWithoutEligibleBandSamples": sum(
            head is not None and decision.eligible_inland_surface is None
            for head, decision in zip(raster.inland_water_heights, decisions)
        ),
        "storedCandidateWithoutEligibleBandSamples": sum(
            stored is not None and head is None
            for stored, head in zip(raster.mapped_water_heights, heads)
        ),
        "outOfBuildRangeWaterHeadSamples": sum(
            head is not None and not minimum <= head < maximum
            for head in raster.mapped_water_heights
        ),
        "outOfBuildRangeInlandHeadSamples": sum(
            head is not None and not minimum <= head < maximum
            for head in raster.inland_water_heights
        ),
        "inlandWaterDisabledSamples": raster.inland_water_enabled.count(0),
        "inlandWaterEnablementMissingSamples": raster.inland_water_enabled.count(None),
        "waterDataIncompleteSamples": sum(
            enabled == 1 and complete == 0
            for enabled, complete in zip(
                raster.inland_water_enabled, raster.water_data_complete
            )
        ),
        "waterCompletenessMissingSamples": raster.water_data_complete.count(None),
        "sourceWaterUnavailableSamples": sum(
            enabled == 1 and available == 0
            for enabled, available in zip(
                raster.inland_water_enabled, raster.source_water_data_available
            )
        ),
        "sourceWaterAvailabilityMissingSamples": raster.source_water_data_available.count(
            None
        ),
        "sourceWaterPixelUnknownSamples": sum(
            enabled == 1 and known == 0
            for enabled, known in zip(
                raster.inland_water_enabled, raster.source_water_pixel_known
            )
        ),
        "sourceWaterPixelSupportMissingSamples": raster.source_water_pixel_known.count(
            None
        ),
        "uncertaintyReasonSampleCounts": {
            str(flag): sum(bool(value & flag) for value in uncertainty)
            for flag in UNCERTAINTY_FLAGS
        },
        "coastlineEdgePairs": east.count(1) + south.count(1),
        "observedNeighbourPairs": sum(value is not None for value in east + south),
        "mappedWaterSamples": sum(head is not None for head in heads),
        "oceanDepthSamples": sum(depth is not None for depth in depths),
        "mappedWaterSurfaceY": _range(raster.mapped_water_heights),
        "eligibleWaterSurfaceY": _range(heads),
        "inlandWaterY": _range(raster.inland_water_heights),
        "oceanDepthBlocks": _range(depths),
        "units": "retained samples; edge counts are adjacent observed sample pairs",
    }


def water_pixels(layer, raster, model_types, types, heads, depths, minimum, maximum):
    pixels, applicable = bytearray(), 0
    for i, mask in enumerate(raster.ocean_mask):
        color = None
        if layer == "coastline" and mask is not None:
            color = tuple(bytes.fromhex(COAST_STOPS[mask]["color"][1:]))
            applicable += 1
        elif layer == "water":
            if model_types[i] != "unresolved":
                color = TYPE_COLORS[model_types[i]]
            applicable += types[i] != "unresolved"
        elif layer == "water-height" and heads[i] is not None:
            color = height_color(heads[i], minimum, maximum)
            applicable += 1
        elif layer == "bathymetry" and depths[i] is not None:
            color = water_color(depths[i])
            applicable += 1
        pixels.extend(bytes(color) + b"\xff" if color is not None else bytes(4))
    return pixels, applicable


def water_legend(layer, minimum, maximum, uncertainty_overlay=True):
    height_stops = [{"y": minimum, "color": "#000000"}]
    if maximum > minimum:
        height_stops.append({"y": maximum, "color": "#ffffff"})
    result = {
        "title": {
            "coastline": "Accepted coastline",
            "water": "Mapped water type",
            "water-height": "Mapped water head",
            "bathymetry": "Ocean bathymetry",
        }[layer],
        "paletteVersion": {
            "coastline": "accepted-ocean-mask-v1",
            "water": "mapped-water-model-types-v2",
            "water-height": HEIGHT_VERSION,
            "bathymetry": WATER_VERSION,
        }[layer],
        "coastlineSwatches": COAST_STOPS,
        "waterTypeSwatches": [
            stop for stop in TYPE_STOPS if stop["type"] != "unresolved"
        ],
        "waterBodyKindCodes": {"0": "NONE", "1": "LAKE", "2": "RIVER"},
        "heightScale": {
            "minY": minimum,
            "maxY": maximum,
            "stops": height_stops,
            "interpolation": "linear block Y to grayscale 0..255; nearest integer, halves up; clamp endpoints; fixed effective build range",
        },
        "waterPaletteVersion": WATER_VERSION,
        "waterDepthStops": WATER_STOPS,
        "waterInterpolation": "piecewise linear RGB in ocean depth blocks; nearest integer, halves up; clamp endpoints",
        "uncertaintyFlags": {
            str(key): value for key, value in UNCERTAINTY_FLAGS.items()
        },
        "boundaryOverlay": {
            "color": "#132731",
            "widthInSampleCells": 0.12,
            "enabled": layer == "coastline",
        },
        "conventions": CONVENTIONS,
        "report": f"{layer}.html",
        "data": f"{layer}.json",
    }
    if uncertainty_overlay:
        result["uncertaintyOverlay"] = {
            "image": f"{layer}-uncertainty.png",
            "color": UNCERTAINTY_COLOR,
            "alpha": 160,
            "defaultVisible": True,
            "flags": {str(key): value for key, value in UNCERTAINTY_FLAGS.items()},
        }
    return result
