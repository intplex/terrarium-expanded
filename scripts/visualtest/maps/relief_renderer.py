"""Offline shaded relief from verified numeric samples; raw PNGs stay aligned."""

import json
from pathlib import Path

import numpy as np

from visualtest.maps import render_cache
from visualtest.maps.raster_colors import color_ramp, grayscale, numbers, rgba_bytes
from visualtest.maps.raster_png import rgba_png, write_new
from visualtest.maps.relief import (
    ELEVATION_VERSION,
    HEIGHT_VERSION,
    SHADING_VERSION,
    WATER_STOPS,
    WATER_VERSION,
    ReliefRaster,
    elevation_stops,
    hillshade,
    mapped_water_surface,
    slope_degrees,
)
from visualtest.maps.relief_report import relief_html
from visualtest.previews.bundle import VerifiedTile

NAMES = ("topography", "height", "hillshade", "slope")
CONVENTIONS = {
    "version": "relief-normal-nw-v1",
    "groundField": "effectiveSolidTopY",
    "preBedField": "terrainY",
    "coordinates": "north up; X east; Z south; one pixel per retained sample",
    "derivatives": "opposite neighbours divided by actual block distance; one-sided only at region edges; missing interior neighbours unavailable",
    "tileSeams": "one-sample neighbours across adjoining tiles; recomputed from current coverage",
    "insufficientAxis": "an axis with one sample has no derivative",
    "slope": "degrees(atan(hypot(dx,dz)))",
    "hillshade": "max(0,(0.5*dx+sqrt(0.5)+0.5*dz)/sqrt(1+dx*dx+dz*dz))",
    "lightAzimuthDegrees": 315,
    "lightAltitudeDegrees": 45,
    "verticalScale": 1,
    "hillshadeGrayscale": "32 + floor(223*intensity + 0.5)",
    "water": "stored mapped candidate validated by production eligibility; flat water unshaded",
    "topographyShading": "RGB multiplied by 0.55 + 0.45*intensity; nearest integer, halves up; only known ground with available relief",
    "unknown": "transparent; checkerboard only decorates the report",
}


def _shared(key, compute):
    value = render_cache.lookup(key)
    return value if value is not None else render_cache.retain(key, compute())


def _mapped_columns(raster, sea, minimum, maximum):
    heads = []
    mapped_water = suppressed = out_of_range = 0
    for index, bed in enumerate(raster.heights):
        stored = raster.mapped_water_heights[index]
        head = mapped_water_surface(
            bed,
            raster.ocean_mask[index],
            raster.inland_water_interior[index],
            raster.water_body_kind[index],
            raster.inland_water_heights[index],
            stored,
            sea,
            minimum,
            maximum,
            inland_enabled=raster.inland_water_enabled[index],
        )
        heads.append(head)
        mapped_water += head is not None
        if stored is not None and head is None:
            suppressed += 1
            out_of_range += not minimum <= stored < maximum
    return heads, mapped_water, suppressed, out_of_range


class ReliefRenderer:
    def __init__(self, name: str):
        if name not in NAMES:
            raise ValueError(f"Unknown relief layer: {name}")
        self.name = name

    def render(
        self,
        tile: VerifiedTile,
        output: Path,
        *,
        map_details: str = "all",
        uncertainty_overlay: bool = True,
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
        map_details: str = "all",
        uncertainty_overlay: bool = True,
    ):
        from visualtest.maps.preview_layers import LayerResult

        if map_details not in ("none", "json", "html", "all"):
            raise ValueError("map_details must be none, json, html or all")
        retain_values = map_details != "none"
        write_values = map_details in ("json", "all")
        write_inspector = map_details in ("html", "all")
        if not tiles or tiles[0].settings is None:
            raise ValueError(
                "Relief requires verified effective settings (build range and sea level)"
            )
        settings = tiles[0].settings
        if any(tile.settings != settings for tile in tiles):
            raise ValueError(
                "Adjoining relief tiles require identical effective settings"
            )
        raster = ReliefRaster.from_tiles(tiles, block_bounds)
        minimum = settings["min_y"]
        build_max = minimum + settings["height"]
        palette_max = min(build_max, settings["max_mountain_y"] + 1)
        sea = settings["sea_level"]
        stops = elevation_stops(minimum, palette_max, sea)
        dx, dz = raster.gradients()
        slopes = (
            _shared(
                ("relief-slopes", id(raster)),
                lambda: [slope_degrees(x, z) for x, z in zip(dx, dz, strict=True)],
            )
            if retain_values or self.name == "slope"
            else None
        )
        shades = _shared(
            ("relief-shades", id(raster)),
            lambda: [hillshade(x, z) for x, z in zip(dx, dz, strict=True)],
        )
        heads, mapped_water, suppressed, out_of_range = _shared(
            ("relief-heads", id(raster), sea, minimum, build_max),
            lambda: _mapped_columns(raster, sea, minimum, build_max),
        )
        depths = (
            _shared(
                ("relief-depths", id(raster), sea, minimum, build_max),
                lambda: [
                    head - bed if head is not None and bed is not None else None
                    for head, bed in zip(heads, raster.heights, strict=True)
                ],
            )
            if retain_values or self.name == "topography"
            else None
        )
        pixels, valid, shaded_ground = self._pixels(
            raster, slopes, shades, depths, minimum, palette_max, stops
        )
        planned = raster.width * raster.height
        ground_valid = sum(value is not None for value in raster.heights)
        relief_valid = sum(value is not None for value in shades)
        coverage = {
            "plannedSamples": planned,
            "validSamples": valid,
            "missingSamples": planned - valid,
            "groundValidSamples": ground_valid,
            "groundMissingSamples": planned - ground_valid,
            "reliefValidSamples": relief_valid,
            "reliefMissingSamples": planned - relief_valid,
            "groundWithoutReliefSamples": ground_valid - relief_valid,
            "shadedGroundSamples": shaded_ground,
            "mappedWaterSamples": mapped_water,
            "suppressedWaterCandidateSamples": suppressed,
            "outOfBuildRangeWaterHeadSamples": out_of_range,
            "outOfScaleGroundSamples": sum(
                value is not None and not minimum <= value < palette_max
                for value in raster.heights
            ),
            "units": "retained samples",
        }
        legend = self._legend(minimum, palette_max - 1, stops)
        if not write_inspector:
            legend.pop("report")
        summary = {
            "schemaVersion": 1,
            "kind": "preview-relief",
            "id": tiles[0].receipt["id"],
            "layer": self.name,
            "blockBounds": raster.bounds,
            "grid": raster.grid,
            "legend": legend,
            "coverage": coverage,
            "mapDetails": map_details,
            "containsSampleValues": False,
        }
        document = None
        if retain_values:
            document = {
                **summary,
                "containsSampleValues": True,
                "xCoordinates": raster.x_coordinates,
                "zCoordinates": raster.z_coordinates,
                "values": {
                    "effectiveSolidTopY": raster.heights,
                    "terrainY": raster.terrain_heights,
                    "dx": dx,
                    "dz": dz,
                    "slopeDegrees": slopes,
                    "hillshade": shades,
                    "mappedWaterSurfaceY": raster.mapped_water_heights,
                    "displayedWaterSurfaceY": heads,
                    "displayedWaterDepth": depths,
                },
            }
        output.mkdir(parents=True, exist_ok=True)
        image = output / f"{self.name}.png"
        write_new(image, rgba_png(raster.width, raster.height, pixels))
        write_new(
            output / f"{self.name}.json",
            (
                json.dumps(
                    document if write_values else summary,
                    allow_nan=False,
                    separators=(",", ":"),
                )
                + "\n"
            ).encode("utf-8"),
        )
        if write_inspector:
            assert document is not None
            write_new(
                output / f"{self.name}.html", relief_html(document).encode("utf-8")
            )
        return LayerResult(image, legend, coverage)

    def _pixels(self, raster, slopes, shades, depths, minimum, maximum, stops):
        ground, shade = numbers(raster.heights), numbers(shades)
        shaded_ground = 0
        if self.name == "height":
            valid = np.isfinite(ground)
            rgb = grayscale(ground, minimum, maximum)
        elif self.name in ("slope", "hillshade"):
            values = numbers(slopes) if self.name == "slope" else shade
            valid = np.isfinite(values)
            safe = np.nan_to_num(values)
            gray = (
                np.floor(255 * safe / 90 + 0.5)
                if self.name == "slope"
                else 32 + np.floor(223 * safe + 0.5)
            )
            rgb = np.repeat(gray[..., None], 3, axis=-1).astype(np.uint8)
        else:
            depth = numbers(depths)
            valid = np.isfinite(ground)
            wet = np.isfinite(depth)
            shaded = valid & ~wet & np.isfinite(shade)
            rgb = color_ramp(ground, stops, "y")
            illumination = 0.55 + 0.45 * np.clip(shade[shaded], 0, 1)
            rgb[shaded] = np.floor(rgb[shaded] * illumination[..., None] + 0.5).astype(
                np.uint8
            )
            rgb[wet] = color_ramp(depth[wet], WATER_STOPS, "depth")
            shaded_ground = int(np.count_nonzero(shaded))
        return rgba_bytes(rgb, valid), int(np.count_nonzero(valid)), shaded_ground

    def _legend(self, minimum, maximum, stops):
        height_stops = [{"y": minimum, "color": "#000000"}]
        if maximum > minimum:
            height_stops.append({"y": maximum, "color": "#ffffff"})
        version = {
            "topography": ELEVATION_VERSION,
            "height": HEIGHT_VERSION,
            "hillshade": SHADING_VERSION,
            "slope": "slope-degrees-grayscale-v1",
        }[self.name]
        return {
            "title": self.name.capitalize(),
            "paletteVersion": version,
            "heightScale": {
                "minY": minimum,
                "maxY": maximum,
                "stops": height_stops,
                "interpolation": "linear block Y to grayscale 0..255; nearest integer, halves up; clamp outside range",
            },
            "elevationStops": stops,
            "interpolation": "piecewise linear RGB in block Y; nearest integer, halves up; clamp outside endpoint stops",
            "waterPaletteVersion": WATER_VERSION,
            "waterDepthStops": WATER_STOPS,
            "waterInterpolation": "piecewise linear RGB in depth blocks; nearest integer, halves up; clamp endpoints",
            "slopeScale": {"minDegrees": 0, "maxDegrees": 90, "grayscale": [0, 255]},
            "conventions": CONVENTIONS,
            "report": f"{self.name}.html",
            "data": f"{self.name}.json",
        }
