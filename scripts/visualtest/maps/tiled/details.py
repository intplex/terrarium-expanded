"""Optional layer metadata and HTML links reuse the shared offline numeric viewer."""

import html

from visualtest.maps.map_viewer import script_json, viewer_markup

from .files import write_bytes
from .images import record_asset
from .policy import DATA_EDGE
from .viewer import DIRECTORY


def configure_details(plan, layers):
    mode = plan.get("renderOptions", {}).get("mapDetails", "none")
    if mode not in ("none", "json", "html", "all"):
        raise ValueError("mapDetails must be none, json, html or all")
    for name, layer in layers.items():
        if mode in ("json", "all"):
            layer["legend"]["data"] = name + ".json"
            layer["metadata"] = f"tiled/overview/{name}.json"
        if mode in ("html", "all"):
            layer["legend"]["report"] = name + ".html"
    return mode


def _publish(store, output, path, content):
    write_bytes(output / path, content.encode("utf-8"))
    record_asset(store, path, len(content.encode("utf-8")))


def publish_details(output, plan, store, layers, viewer, mode):
    if mode in ("json", "all"):
        for name, layer in layers.items():
            metadata = dict(
                schemaVersion=1,
                kind="preview-tiled-map-metadata",
                id=plan["id"],
                layer=name,
                blockBounds=plan["blockBounds"],
                grid=plan["grid"],
                overviewGrid=plan.get("overviewGrid"),
                samplePercent=plan.get("samplePercent", 100),
                samplingSeed=plan.get("samplingSeed", plan["seed"]),
                coverage=layer["coverage"],
                legend=layer["legend"],
                renderPolicy=layer["levelPolicy"],
                pathsRelativeTo="bundle-root",
                viewer=viewer,
                numericData=dict(
                    policy="shared-packed-numeric-chunks",
                    manifest=viewer,
                    tileSize=DATA_EDGE,
                    inventory="dataTiles",
                    owners="ownerTiles",
                ),
                images=dict(
                    staticOverview=layer["image"], pyramidLayer=name, manifest=viewer
                ),
            )
            _publish(store, output, layer["metadata"], script_json(metadata) + "\n")
    if mode in ("html", "all"):
        contents = (
            '<!doctype html><html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<base href="../../"><title>Terrain coordinate inspector</title>'
            "<style>body{font:16px system-ui;margin:1rem;background:#172029;color:#eee}a{color:#9ddaff}</style>"
            '</head><body><h1>Terrain coordinate inspector</h1><p><a href="report.html">Regional report</a></p>'
            + viewer_markup(output, viewer)
            + '<script>addEventListener("DOMContentLoaded",()=>{'
            "window.TerrainMapViewer?.setLayer(decodeURIComponent(location.hash.slice(1)));});</script></body></html>"
        )
        _publish(store, output, f"{DIRECTORY}/inspect.html", contents)
        for name, layer in layers.items():
            title = html.escape(layer["legend"].get("title", name))
            target = f"../viewer/inspect.html#{name}"
            contents = (
                '<!doctype html><html lang="en"><meta charset="utf-8">'
                f'<meta http-equiv="refresh" content="0;url={target}"><title>{title}</title>'
                f'<h1>{title}</h1><p><a href="{target}">Open the shared offline coordinate inspector</a></p></html>'
            )
            _publish(store, output, f"tiled/overview/{name}.html", contents)
