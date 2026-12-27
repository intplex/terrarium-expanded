"""Mapped-water maps from verified production samples, without a game runtime.

The accepted ocean mask, inland kind, independent ocean candidate and combined
mapped head remain separate. Coast outlines and uncertainty are aligned report
overlays; raw PNGs retain exactly one pixel per sample.
"""

from __future__ import annotations

from collections import Counter
import json
from pathlib import Path

from preview_bundle import VerifiedTile
from raster_png import rgba_png, write_new
from relief import (
    HEIGHT_VERSION,
    WATER_STOPS,
    WATER_VERSION,
    ReliefRaster,
    height_color,
    mapped_water_decision,
    tile_destinations,
    water_color,
)
from water_report import water_html

NAMES = ("coastline", "water", "water-height", "bathymetry")
TYPE_STOPS = [
    {"type": "dry", "label": "Dry / no eligible mapped band", "color": "#d9caac"},
    {"type": "ocean", "label": "Ocean", "color": "#176ca6"},
    {"type": "LAKE", "label": "LAKE", "color": "#25a6a1"},
    {
        "type": "RIVER",
        "label": "RIVER (includes unresolved or oversized water bodies)",
        "color": "#6259c8",
    },
    {"type": "unresolved", "label": "Unresolved support", "color": "#ce4baf"},
]
TYPE_COLORS = {
    stop["type"]: tuple(bytes.fromhex(stop["color"][1:])) for stop in TYPE_STOPS
}
COAST_STOPS = [
    {"code": 0, "label": "Accepted non-ocean", "color": "#e3d7bc"},
    {"code": 1, "label": "Accepted ocean", "color": "#2477ac"},
]
UNCERTAINTY_FLAGS = {
    1: "effective solid top unobserved",
    2: "accepted ocean classification unobserved",
    4: "inland-water enablement unobserved",
    8: "water completeness unobserved",
    16: "water inputs incomplete",
    32: "source-water availability unobserved",
    64: "source-water data unavailable",
    128: "source-water pixel support unobserved",
    256: "source-water pixel unknown (including unknown seasonal data)",
    512: "water kind unobserved",
    1024: "mapped head unobserved",
    2048: "inland head unobserved for a non-NONE water kind",
    4096: "retained mapped candidate missing despite a production candidate",
    8192: "retained mapped candidate disagrees with the production candidate",
}
UNCERTAINTY_COLOR = "#d946b8"
CONVENTIONS = {
    "version": "mapped-water-maps-v1",
    "coordinates": "north up; X east; Z south; one PNG pixel per retained sample",
    "coast": "accepted oceanMask only; never inferred from height, biome or colour",
    "boundaries": "four-neighbour observed oceanMask transitions; drawn between adjacent sample cells, including tile seams; no frame or missing-neighbour edges",
    "coarseEdges": "an edge lies between the two retained sample coordinates; only native-resolution follow-up can resolve finer channels",
    "oceanCandidate": "sea_level - 1 when oceanMask is accepted and effectiveSolidTopY < sea_level - 1",
    "inlandCandidate": "retained inlandWaterY only with enabled inland water and non-NONE production waterBodyKind; interior alone cannot create a band",
    "mappedHead": "retained combined candidate, validated against production max(ocean candidate,inland candidate) and actual build-range/band eligibility",
    "bathymetry": "independent eligible ocean candidate minus effectiveSolidTopY; inland depth excluded even when masks overlap",
    "uncertainty": "optional separate aligned magenta overlay on observed samples only; pending tiles remain transparent; valid model numbers may coexist with incomplete source support",
    "waterTypeDisplay": "base colours show the production model type; unresolved model types and pending samples are transparent. Supported type counts remain separate from model counts",
    "dry": "no eligible mapped band; this does not identify a particular recovery or suppression action",
    "fluids": "mapped surface model only; actual blocks and fluid updates require Minecraft verification",
}


def _range(values):
    observed = [value for value in values if value is not None]
    return (
        {"min": min(observed), "max": max(observed)}
        if observed
        else {"min": None, "max": None}
    )


def _uncertainty(raster: ReliefRaster, i: int) -> int:
    flags = 0
    if raster.heights[i] is None:
        flags |= 1
    if raster.ocean_mask[i] is None:
        flags |= 2
    enabled = raster.inland_water_enabled[i]
    if enabled is None:
        flags |= 4
    if raster.water_body_kind[i] is None:
        flags |= 512
    if raster.validity["mappedWaterSurfaceY"][i] == 0:
        flags |= 1024
    if (
        enabled != 0
        and raster.water_body_kind[i] in (1, 2)
        and raster.validity["inlandWaterY"][i] == 0
    ):
        flags |= 2048
    # Disabled support is separate from unavailable inputs. True defaults in
    # disabled production samples do not certify a source-water tile read.
    if enabled != 0:
        for value, missing, incomplete in (
            (raster.water_data_complete[i], 8, 16),
            (raster.source_water_data_available[i], 32, 64),
            (raster.source_water_pixel_known[i], 128, 256),
        ):
            flags |= missing if value is None else incomplete if value == 0 else 0
    return flags


def coastline_edges(raster: ReliefRaster) -> tuple[list[int | None], list[int | None]]:
    """Transitions toward east/south, never around the frame or missing data."""
    east: list[int | None] = [None] * len(raster.ocean_mask)
    south: list[int | None] = [None] * len(raster.ocean_mask)
    for v in range(raster.height):
        for u in range(raster.width):
            i = v * raster.width + u
            mask = raster.ocean_mask[i]
            if mask is None:
                continue
            if u + 1 < raster.width and raster.ocean_mask[i + 1] is not None:
                east[i] = int(mask != raster.ocean_mask[i + 1])
            if (
                v + 1 < raster.height
                and raster.ocean_mask[i + raster.width] is not None
            ):
                south[i] = int(mask != raster.ocean_mask[i + raster.width])
    return east, south


class WaterRenderer:
    def __init__(self, name: str):
        if name not in NAMES:
            raise ValueError(f"Unknown water layer: {name}")
        self.name = name

    def render(
        self,
        tile: VerifiedTile,
        output: Path,
        *,
        map_details="all",
        uncertainty_overlay=True,
    ):
        return self.render_tiles(
            [tile],
            output,
            map_details=map_details,
            uncertainty_overlay=uncertainty_overlay,
        )

    def render_tiles(
        self,
        tiles: list[VerifiedTile],
        output: Path,
        block_bounds: dict | None = None,
        *,
        map_details="all",
        uncertainty_overlay=True,
    ):
        from preview_layers import LayerResult

        if map_details not in ("none", "json", "html", "all"):
            raise ValueError("map_details must be none, json, html or all")
        if type(uncertainty_overlay) is not bool:
            raise ValueError("uncertainty_overlay must be a boolean")

        if not tiles or tiles[0].settings is None:
            raise ValueError(
                "Water maps require verified effective build range and sea level"
            )
        settings = tiles[0].settings
        if any(tile.settings != settings for tile in tiles):
            raise ValueError(
                "Adjoining water tiles require identical effective settings"
            )
        raster = ReliefRaster.from_tiles(tiles, block_bounds)
        observed = bytearray(raster.width * raster.height)
        for tile in tiles:
            for destination in tile_destinations(
                tile, raster.bounds, raster.width, raster.grid["blocksPerPixel"]
            ):
                observed[destination] = 1
        minimum, maximum = settings["min_y"], settings["min_y"] + settings["height"]
        sea = settings["sea_level"]
        # Pending overview pixels share one immutable empty decision. A sparse
        # regional map must not allocate a production decision object for every
        # tile that has not been sampled yet.
        pending_decision = mapped_water_decision(
            None,
            None,
            None,
            None,
            None,
            None,
            sea,
            minimum,
            maximum,
            inland_enabled=None,
        )
        decisions = [
            (
                mapped_water_decision(
                    bed,
                    raster.ocean_mask[i],
                    raster.inland_water_interior[i],
                    raster.water_body_kind[i],
                    raster.inland_water_heights[i],
                    raster.mapped_water_heights[i],
                    sea,
                    minimum,
                    maximum,
                    inland_enabled=raster.inland_water_enabled[i],
                )
                if observed[i]
                else pending_decision
            )
            for i, bed in enumerate(raster.heights)
        ]
        heads = [decision.eligible_surface for decision in decisions]
        ocean_heads = [decision.eligible_ocean_surface for decision in decisions]
        depths = [
            head - bed if head is not None and bed is not None else None
            for head, bed in zip(ocean_heads, raster.heights)
        ]
        uncertainty = [
            _uncertainty(raster, i) if observed[i] else 0 for i in range(len(heads))
        ]
        for i, decision in enumerate(decisions):
            uncertainty[i] |= {
                "missing-candidate": 4096,
                "inconsistent-candidate": 8192,
            }.get(decision.status, 0)
        model_types = []
        for i, decision in enumerate(decisions):
            if (
                raster.heights[i] is None
                or raster.ocean_mask[i] is None
                or decision.status in ("missing-candidate", "inconsistent-candidate")
            ):
                kind = "unresolved"
            elif decision.eligible_surface is None:
                kind = "dry"
            elif decision.eligible_surface == decision.eligible_ocean_surface:
                kind = "ocean"
            elif decision.eligible_surface == decision.eligible_inland_surface:
                kind = {1: "LAKE", 2: "RIVER"}.get(
                    raster.water_body_kind[i] or 0, "unresolved"
                )
            else:
                kind = "unresolved"
            model_types.append(kind)
        types = [
            "unresolved" if flags else kind
            for flags, kind in zip(uncertainty, model_types)
        ]
        statuses = self._statuses(raster, decisions, types, heads, depths)
        east, south = coastline_edges(raster)
        pixels, applicable = self._pixels(
            raster, model_types, types, heads, depths, minimum, maximum
        )
        coverage = self._coverage(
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
        )
        coverage["observedSamples"] = sum(observed)
        coverage["pendingSamples"] = len(observed) - sum(observed)
        coverage["displayedModelSamples"] = sum(
            kind != "unresolved" for kind in model_types
        )
        legend = self._legend(minimum, maximum - 1, uncertainty_overlay)
        if map_details not in ("html", "all"):
            legend.pop("report")
        document = {
            "schemaVersion": 1,
            "kind": "preview-water",
            "id": tiles[0].receipt["id"],
            "layer": self.name,
            "blockBounds": raster.bounds,
            "grid": raster.grid,
            "legend": legend,
            "coverage": coverage,
            "details": "summary",
        }
        if map_details != "none":
            document.update(
                {
                    "xCoordinates": raster.x_coordinates,
                    "zCoordinates": raster.z_coordinates,
                    "details": "samples",
                    "values": {
                        "effectiveSolidTopY": raster.heights,
                        "terrainY": raster.terrain_heights,
                        "oceanMask": raster.ocean_mask,
                        "inlandWaterInterior": raster.inland_water_interior,
                        "waterBodyKind": raster.water_body_kind,
                        "inlandWaterEnabled": raster.inland_water_enabled,
                        "waterDataComplete": raster.water_data_complete,
                        "sourceWaterDataAvailable": raster.source_water_data_available,
                        "sourceWaterPixelKnown": raster.source_water_pixel_known,
                        "inlandWaterY": raster.inland_water_heights,
                        "mappedWaterSurfaceY": raster.mapped_water_heights,
                        "oceanCandidateY": [
                            decision.ocean_candidate for decision in decisions
                        ],
                        "combinedCandidateY": [
                            decision.combined_candidate for decision in decisions
                        ],
                        "eligibleWaterSurfaceY": heads,
                        "eligibleOceanSurfaceY": ocean_heads,
                        "oceanDepthBlocks": depths,
                        "modelWaterType": model_types,
                        "waterType": types,
                        "uncertaintyFlags": uncertainty,
                        "coastlineEastEdge": east,
                        "coastlineSouthEdge": south,
                        "waterDecisionStatus": [
                            decision.status for decision in decisions
                        ],
                        "layerStatus": statuses,
                    },
                    "validity": raster.validity,
                }
            )
        output.mkdir(parents=True, exist_ok=True)
        image = output / f"{self.name}.png"
        write_new(image, rgba_png(raster.width, raster.height, pixels))
        if uncertainty_overlay:
            overlay = bytearray()
            for flags in uncertainty:
                overlay.extend(
                    bytes.fromhex(UNCERTAINTY_COLOR[1:]) + b"\xa0"
                    if flags
                    else bytes(4)
                )
            write_new(
                output / f"{self.name}-uncertainty.png",
                rgba_png(raster.width, raster.height, overlay),
            )
        sidecar = document
        if map_details == "html":
            sidecar = {
                key: value
                for key, value in document.items()
                if key not in ("xCoordinates", "zCoordinates", "values", "validity")
            }
            sidecar["details"] = "summary"
        write_new(
            output / f"{self.name}.json",
            (json.dumps(sidecar, allow_nan=False, separators=(",", ":")) + "\n").encode(
                "utf-8"
            ),
        )
        if map_details in ("html", "all"):
            write_new(
                output / f"{self.name}.html", water_html(document).encode("utf-8")
            )
        return LayerResult(image, legend, coverage)

    def _statuses(self, raster, decisions, types, heads, depths):
        statuses = []
        for i, decision in enumerate(decisions):
            if self.name == "coastline":
                status = "valid" if raster.ocean_mask[i] is not None else "unobserved"
            elif self.name == "water":
                status = "valid" if types[i] != "unresolved" else "unobserved"
            elif self.name == "bathymetry":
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

    def _coverage(
        self,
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
                mask == 1 and head is None
                for mask, head in zip(raster.ocean_mask, heads)
            ),
            "oceanClassifiedWithoutEligibleOceanBandSamples": sum(
                mask == 1 and head is None
                for mask, head in zip(raster.ocean_mask, ocean_heads)
            ),
            "oceanAndInlandInteriorSamples": sum(
                mask == 1 and interior == 1
                for mask, interior in zip(
                    raster.ocean_mask, raster.inland_water_interior
                )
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
            "inlandWaterEnablementMissingSamples": raster.inland_water_enabled.count(
                None
            ),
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

    def _pixels(self, raster, model_types, types, heads, depths, minimum, maximum):
        pixels, applicable = bytearray(), 0
        for i, mask in enumerate(raster.ocean_mask):
            color = None
            if self.name == "coastline" and mask is not None:
                color = tuple(bytes.fromhex(COAST_STOPS[mask]["color"][1:]))
                applicable += 1
            elif self.name == "water":
                if model_types[i] != "unresolved":
                    color = TYPE_COLORS[model_types[i]]
                applicable += types[i] != "unresolved"
            elif self.name == "water-height" and heads[i] is not None:
                color = height_color(heads[i], minimum, maximum)
                applicable += 1
            elif self.name == "bathymetry" and depths[i] is not None:
                color = water_color(depths[i])
                applicable += 1
            pixels.extend(bytes(color) + b"\xff" if color is not None else bytes(4))
        return pixels, applicable

    def _legend(self, minimum, maximum, uncertainty_overlay=True):
        height_stops = [{"y": minimum, "color": "#000000"}]
        if maximum > minimum:
            height_stops.append({"y": maximum, "color": "#ffffff"})
        result = {
            "title": {
                "coastline": "Accepted coastline",
                "water": "Mapped water type",
                "water-height": "Mapped water head",
                "bathymetry": "Ocean bathymetry",
            }[self.name],
            "paletteVersion": {
                "coastline": "accepted-ocean-mask-v1",
                "water": "mapped-water-model-types-v2",
                "water-height": HEIGHT_VERSION,
                "bathymetry": WATER_VERSION,
            }[self.name],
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
                "enabled": self.name == "coastline",
            },
            "conventions": CONVENTIONS,
            "report": f"{self.name}.html",
            "data": f"{self.name}.json",
        }
        if uncertainty_overlay:
            result["uncertaintyOverlay"] = {
                "image": f"{self.name}-uncertainty.png",
                "color": UNCERTAINTY_COLOR,
                "alpha": 160,
                "defaultVisible": True,
                "flags": {str(key): value for key, value in UNCERTAINTY_FLAGS.items()},
            }
        return result
