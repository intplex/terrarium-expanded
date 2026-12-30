"""Publish bounded, crop-aligned PNGs and a local viewer from verified columns."""

import uuid
from pathlib import Path

from visualtest.analysis.inspection.window import load_window
from visualtest.previews.bundle import SPACINGS, digest, filesystem_path, integer
from visualtest.previews.regional.layout import MAX_OVERVIEW_PIXELS, overview_grid
from visualtest.runtime.publication import atomic_json

from .image_report import image_manifest, write_image_report
from .preview_layers import select_layers
from .raster_png import rgba_png, write_new
from .tiled.pyramid import tile_rgba
from .tiled.window import render_window


def export_images(
    preview,
    output,
    layers=None,
    *,
    block_bounds=None,
    geographic_bounds=None,
    minimum_spacing=1,
    scale=1,
):
    root, output = Path(preview).resolve(strict=True), Path(output).resolve()
    if output.is_relative_to(root) or root.is_relative_to(output):
        raise ValueError("Image output must be separate from the preview")
    if output.exists():
        raise FileExistsError(f"Image output must be a new directory: {output}")
    names = select_layers(layers)
    if not names:
        raise ValueError("Image export requires at least one map layer")
    integer(scale, "scale", 1, 16)
    if minimum_spacing not in SPACINGS or (scale > 1 and minimum_spacing != 1):
        raise ValueError("Choose one supported spacing or magnification")
    if block_bounds is not None and geographic_bounds is not None:
        raise ValueError("Choose either geographic or block bounds")
    source, zoom, percent, requested, bounds = load_window(
        root,
        block_bounds,
        geographic_bounds,
        relief=bool(set(names) & {"topography", "slope", "hillshade"}),
        max_columns=MAX_OVERVIEW_PIXELS // (scale * scale) if scale > 1 else None,
    )
    if "biomes" in names and "biomeId" not in source.fields:
        raise ValueError(
            "No retained biome IDs. Create a preview with --layers biomes."
        )
    grid = overview_grid(bounds, minimum_spacing)
    spacing = grid["blocksPerPixel"]
    width, height = grid["width"] * scale, grid["height"] * scale
    sums, legends, painted, coverage, references = render_window(
        source, bounds, grid, names, percent
    )
    source.assert_unchanged()
    filesystem_path(output).mkdir(parents=True, exist_ok=False)
    images = {}
    for name in names:
        pixels = sums.pop(name)
        if spacing > 1:
            pixels = tile_rgba(
                name,
                spacing.bit_length() - 1,
                0,
                0,
                pixels,
                bounds["maxXExclusive"] - bounds["minX"],
                bounds["maxZExclusive"] - bounds["minZ"],
                sampled=percent < 100,
            )
        if scale > 1:
            pixels = pixels.repeat(scale, axis=0).repeat(scale, axis=1)
        path = output / (name + ".png")
        write_new(filesystem_path(path), rgba_png(width, height, pixels.tobytes()))
        # Shared viewer legends also describe interactive overlays and the
        # original sample grid. These standalone PNGs contain only base colors.
        legend = legends[name]
        legend.pop("boundaryOverlay", None)
        conventions = legend.setdefault("conventions", {})
        conventions.pop("boundaries", None)
        conventions["coordinates"] = (
            "North up, X east and Z south. See image.json for bounds and scale."
        )
        images[name] = dict(
            path=path.name,
            sha256=digest(path),
            paintedColumns=painted[name],
            legend=legend,
        )
    summary = dict(
        kind="preview-image",
        schemaVersion=1,
        id="image-" + uuid.uuid4().hex,
        parent=dict(source.parent, status=source.index["status"]),
        seed=source.index["seed"],
        zoom=zoom,
        requestedBlockBounds=requested,
        blockBounds=bounds,
        width=width,
        height=height,
        blocksPerPixel=spacing / scale,
        pixelScale=scale,
        cellBlocks=spacing,
        samplePercent=percent,
        coverage=coverage,
    )
    source.assert_unchanged()
    report = write_image_report(output, image_manifest(summary, images))
    atomic_json(
        output / "image.json",
        dict(
            **summary,
            report=report.name,
            geographicBounds=geographic_bounds,
            layers=images,
            tileReceipts=references,
            coordinates="North up, X east and Z south. Pixel (u,v) starts at minX + (u // pixelScale) * cellBlocks, minZ + (v // pixelScale) * cellBlocks. Final cells clip to the exclusive bounds.",
            evidence="Production surface model. Missing samples stay unobserved. Partial sampling yields estimates. Placed blocks and fluids require Minecraft verification.",
        ),
    )
    return dict(
        **summary,
        manifest=str(output / "image.json"),
        report=str(report),
        images={name: str(output / item["path"]) for name, item in images.items()},
    )
