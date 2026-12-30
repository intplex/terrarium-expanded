"""Render aligned water maps from verified production samples."""

from __future__ import annotations

import json
from pathlib import Path

from visualtest.maps.raster_png import rgba_png, write_new
from visualtest.maps.relief import (
    ReliefRaster,
    mapped_water_decision,
    tile_destinations,
)
from visualtest.maps.water_analysis import (
    water_coverage,
    water_legend,
    water_pixels,
    water_statuses,
)
from visualtest.maps.water_policy import (
    NAMES,
    UNCERTAINTY_COLOR,
    _uncertainty,
    coastline_edges,
)
from visualtest.maps.water_report import water_html
from visualtest.previews.bundle import VerifiedTile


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
        from visualtest.maps.preview_layers import LayerResult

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
        statuses = water_statuses(self.name, raster, decisions, types, heads, depths)
        east, south = coastline_edges(raster)
        pixels, applicable = water_pixels(
            self.name, raster, model_types, types, heads, depths, minimum, maximum
        )
        coverage = water_coverage(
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
        legend = water_legend(self.name, minimum, maximum - 1, uncertainty_overlay)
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
