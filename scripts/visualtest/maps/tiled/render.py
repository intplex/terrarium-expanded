"""Vectorized native colors with a one-block relief halo and fixed palettes."""

import copy

import numpy as np

from visualtest.maps.raster_colors import grayscale
from visualtest.maps.relief import WATER_STOPS, elevation_stops
from visualtest.maps.relief_renderer import ReliefRenderer
from visualtest.maps.water_analysis import water_legend
from visualtest.maps.water_policy import (
    COAST_STOPS,
    TYPE_COLORS,
    UNCERTAINTY_COLOR,
    UNCERTAINTY_FLAGS,
)

from .optional_layers import optional_rgba, uncertainty_flags


def _palette(values, stops, key):
    safe = np.nan_to_num(values, nan=0.0)
    positions = [value[key] for value in stops]
    colors = [tuple(bytes.fromhex(value["color"][1:])) for value in stops]
    return np.stack(
        [
            np.floor(
                np.interp(safe, positions, [color[channel] for color in colors]) + 0.5
            )
            for channel in range(3)
        ],
        axis=-1,
    ).astype(np.uint8)


def _rgba(rgb, valid):
    result = np.zeros((*valid.shape, 4), dtype=np.uint8)
    result[..., :3] = np.where(valid[..., None], rgb, 0)
    result[..., 3] = np.where(valid, 255, 0)
    return result


def _gradients(source, owner, ground):
    x, z, width, height = owner.window
    halo = source.halo(owner, ground)
    dx = (halo[1:-1, 2:] - halo[1:-1, :-2]) / 2
    dz = (halo[2:, 1:-1] - halo[:-2, 1:-1]) / 2
    if x == 0:
        dx[:, 0] *= 2
    if x + width == source.width:
        dx[:, -1] *= 2
    if z == 0:
        dz[0, :] *= 2
    if z + height == source.height:
        dz[-1, :] *= 2
    if source.width == 1:
        dx[:] = np.nan
    if source.height == 1:
        dz[:] = np.nan
    return dx, dz


def render_native(source, owner, arrays, data, names):
    settings = owner.tile.effective_settings()
    minimum, maximum = settings["min_y"], settings["min_y"] + settings["height"]
    palette_max = min(maximum, settings["max_mountain_y"] + 1)
    stops = elevation_stops(minimum, palette_max, settings["sea_level"])
    metadata = {name: plane.metadata for name, plane in owner.tile.planes.items()}
    shades = slopes = np.full(data.ground.shape, np.nan)
    if any(name in ("topography", "hillshade", "slope") for name in names):
        dx, dz = _gradients(source, owner, data.ground)
        if "topography" in names or "hillshade" in names:
            shades = np.maximum(
                0, (0.5 * dx + np.sqrt(0.5) + 0.5 * dz) / np.sqrt(dx * dx + 1 + dz * dz)
            )
        if "slope" in names:
            slopes = np.degrees(np.arctan(np.hypot(dx, dz)))
    results, legends, classes, coverages = {}, {}, {}, {}
    overlays = source.plan.get("renderOptions", {}).get("uncertaintyOverlay", True)
    flags = (
        uncertainty_flags(arrays, metadata, data.status)
        if overlays
        and any(
            name in ("water", "coastline", "water-height", "bathymetry")
            for name in names
        )
        else None
    )
    for name in names:
        known = np.isfinite(data.ground)
        category = None
        if name == "topography":
            rgb = _palette(data.ground, stops, "y")
            illumination = np.where(np.isfinite(shades), 0.55 + 0.45 * shades, 1.0)
            rgb = np.floor(rgb * illumination[..., None] + 0.5).astype(np.uint8)
            wet = np.isfinite(data.heads)
            rgb = np.where(
                wet[..., None],
                _palette(data.heads - data.ground, WATER_STOPS, "depth"),
                rgb,
            )
        elif name == "height":
            rgb = grayscale(data.ground, minimum, palette_max)
        elif name in ("hillshade", "slope"):
            known = np.isfinite(data.ground) & np.isfinite(
                shades if name == "hillshade" else slopes
            )
            gray = (
                32 + np.floor(223 * np.nan_to_num(shades) + 0.5)
                if name == "hillshade"
                else np.floor(255 * np.nan_to_num(slopes) / 90 + 0.5)
            )
            rgb = np.repeat(gray[..., None], 3, axis=-1).astype(np.uint8)
        elif name == "water":
            palette = np.asarray(
                [TYPE_COLORS[key] for key in ("dry", "ocean", "LAKE", "RIVER")],
                dtype=np.uint8,
            )
            known, category = data.classes != 255, data.classes
            rgb = palette[np.where(known, data.classes, 0)]
        elif name == "coastline":
            field = data.fields["oceanMask"]
            known = field["validity"] == 1
            category = np.where(known, field["values"], 255).astype(np.uint8)
            palette = np.asarray(
                [tuple(bytes.fromhex(value["color"][1:])) for value in COAST_STOPS],
                dtype=np.uint8,
            )
            rgb = palette[np.where(known, field["values"], 0)]
        elif name == "water-height":
            known = np.isfinite(data.heads)
            gray = np.floor(
                np.clip(
                    (np.nan_to_num(data.heads) - minimum) / (maximum - minimum - 1),
                    0,
                    1,
                )
                * 255
                + 0.5
            )
            rgb = np.repeat(gray[..., None], 3, axis=-1).astype(np.uint8)
        elif name == "bathymetry":
            known = np.isfinite(data.ocean_heads) & np.isfinite(data.ground)
            rgb = _palette(data.ocean_heads - data.ground, WATER_STOPS, "depth")
        elif name in ("quality", "biomes"):
            rgba, legend, coverage = optional_rgba(
                name, arrays, data.fields, settings, metadata
            )
            results[name], legends[name], coverages[name] = rgba, legend, coverage
            continue
        else:
            raise ValueError(f"Unsupported dense map: {name}")
        results[name] = _rgba(rgb, known)
        if category is not None:
            classes[name] = category
        if name in ("topography", "height", "hillshade", "slope"):
            legend = ReliefRenderer(name)._legend(minimum, palette_max - 1, stops)
        else:
            legend = water_legend(name, minimum, maximum - 1, overlays)
        legends[name] = copy.deepcopy(legend)
        coverages[name] = dict(validSamples=int(np.count_nonzero(known)))
        if "uncertaintyOverlay" in legend:
            assert flags is not None
            observed = (
                arrays["columnValid"] != 0
                if source.plan.get("samplePercent", 100) < 100
                else np.ones(known.shape, dtype=np.bool_)
            )
            flagged = (flags != 0) & observed
            overlay = np.zeros((*known.shape, 5), dtype=np.uint8)
            overlay[..., :3] = np.where(
                flagged[..., None], tuple(bytes.fromhex(UNCERTAINTY_COLOR[1:])), 0
            )
            overlay[..., 3] = np.where(flagged, 160, 0)
            overlay[..., 4] = observed
            results[name + "-uncertainty"] = overlay
            coverages[name]["uncertainSamples"] = int(np.count_nonzero(flagged))
            coverages[name]["uncertaintyReasonSampleCounts"] = {
                str(bit): int(np.count_nonzero((flags & bit != 0) & observed))
                for bit in UNCERTAINTY_FLAGS
            }
    if source.plan.get("samplePercent", 100) < 100:
        unselected = arrays["columnValid"] == 0
        count = int(np.count_nonzero(unselected))
        for image in results.values():
            image[unselected] = 0
        for values in coverages.values():
            values["unselectedSamples"] = count
    for name, legend in legends.items():
        legend.pop("data", None)
        legend.pop("report", None)
        if source.plan.get("samplePercent", 100) < 100:
            convention = (
                "Estimated strict majority of observed selected block columns; ties show land; zero observed support stays transparent."
                if name in classes
                else "Observed-sample average of native model colors and opacity; unselected blocks are unobserved; inspect native blocks for individual values or categories."
            )
        else:
            convention = (
                "Strict majority of native block columns; ties show land; missing coverage stays transparent."
                if name in classes
                else "Area average of native model colors and opacity; inspect native blocks for individual values or categories."
            )
        legend.setdefault("conventions", {})["overview"] = convention
    return results, legends, classes, coverages
