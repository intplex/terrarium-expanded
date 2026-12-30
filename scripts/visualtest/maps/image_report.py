"""Open exported PNGs in the same local pan/zoom viewer as terrain previews."""

from html import escape

from visualtest.previews.bundle import filesystem_path

from .map_viewer import ASSETS, script_json
from .raster_png import write_new


def image_manifest(summary, images):
    """A magnified PNG still has just one navigable cell per source footprint."""
    scale = summary["pixelScale"]
    width, height = summary["width"] // scale, summary["height"] // scale
    coverage = summary["coverage"]
    layers = []
    for name, image in images.items():
        layers.append(
            dict(
                id=name,
                title=image["legend"].get("title", name),
                legend=image["legend"],
                image=image["path"],
                imageLabel="Exported PNG",
                metadata="image.json",
                levels=[
                    dict(
                        level=0,
                        width=width,
                        height=height,
                        tileSize=max(width, height),
                        pixelScale=scale,
                        template=image["path"],
                    )
                ],
            )
        )
    return dict(
        kind="preview-map-viewer",
        schemaVersion=1,
        id=summary["id"],
        title="Region image",
        zoom=summary["zoom"],
        blockBounds=summary["blockBounds"],
        grid=dict(width=width, height=height, blocksPerPixel=summary["cellBlocks"]),
        samplePercent=summary["samplePercent"],
        coverage=dict(
            plannedSamples=coverage["plannedColumns"],
            validSamples=coverage["validColumns"],
        ),
        layers=layers,
        imageOnly=True,
        dataTiles=[],
    )


def write_image_report(output, manifest):
    """Inline the shipped viewer code so a PNG export needs no script sidecars."""

    def asset(name):
        return (ASSETS / name).read_text(encoding="utf-8")

    title = escape(manifest["title"])
    links = " · ".join(
        f'<a href="{escape(layer["image"])}">{escape(layer["title"])} PNG</a>'
        for layer in manifest["layers"]
    )
    page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title>
<style>
body{{background:#0c161f;color:#e8eef3;font:1rem system-ui,sans-serif;margin:1rem}}
a{{color:#91d2ff}} #terrain-viewer .tv-canvas{{height:clamp(20rem,64vh,64rem)}}
{asset("map-viewer.css")}
</style></head><body>
<main id="terrain-viewer"></main>
<noscript>Enable JavaScript to pan and zoom, or open a PNG below.</noscript>
<p>{links}</p>
<script id="terrain-viewer-manifest" type="application/json">{script_json(manifest)}</script>
<script>{asset("map-viewer-raster.js")}</script>
<script>{asset("map-viewer.js")}</script>
</body></html>"""
    report = output / "report.html"
    write_new(filesystem_path(report), page.encode("utf-8"))
    return report
