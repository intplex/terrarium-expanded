"""Offline surface-source biome map, legend and coordinate-linked ID inspection."""

import json
from collections import Counter
from html import escape
from pathlib import Path

from visualtest.maps.biome_palette import VERSION, biome_color
from visualtest.maps.raster_png import rgba_png as _png
from visualtest.maps.raster_png import write_new as _write
from visualtest.maps.relief import _bounds, tile_destinations
from visualtest.previews.bundle import MAX_REGIONAL_SAMPLES, VerifiedTile

TITLE = "Surface biome source"
POLICY = (
    "Production surface source at floorDiv(x,4), floorDiv(z,4), using the "
    "quart-cell block origin. No underground delegation or block-level biome "
    "blending. A generated chunk can select a different biome at its sampled "
    "height or near a blended boundary."
)


class SurfaceBiomeRenderer:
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
        detailed = map_details != "none"
        detailed_json = map_details in ("json", "all")
        detailed_html = map_details in ("html", "all")

        if not tiles or any("biomeId" not in tile.planes for tile in tiles):
            raise ValueError(
                "Surface biome source requires a stored biomeId plane. "
                "Create a new preview with --layers biomes; rendering never "
                "loads registry data or starts a producer."
            )
        tile = tiles[0]
        bounds = _bounds(
            block_bounds
            or tile.receipt.get("globalGrid", {}).get("blockBounds")
            or {
                "minX": min(t.receipt["blockBounds"]["minX"] for t in tiles),
                "minZ": min(t.receipt["blockBounds"]["minZ"] for t in tiles),
                "maxXExclusive": max(
                    t.receipt["blockBounds"]["maxXExclusive"] for t in tiles
                ),
                "maxZExclusive": max(
                    t.receipt["blockBounds"]["maxZExclusive"] for t in tiles
                ),
            }
        )
        spacing = tile.receipt["grid"]["blocksPerPixel"]
        width = (bounds["maxXExclusive"] - bounds["minX"] + spacing - 1) // spacing
        height = (bounds["maxZExclusive"] - bounds["minZ"] + spacing - 1) // spacing
        if width * height > MAX_REGIONAL_SAMPLES:
            raise ValueError("Biome raster exceeds 16,777,216 retained samples")
        grid = (
            dict(tile.receipt["grid"])
            if len(tiles) == 1 and bounds == tile.receipt["blockBounds"]
            else dict(
                tile.receipt["grid"],
                width=width,
                height=height,
                anchorX=bounds["minX"],
                anchorZ=bounds["minZ"],
            )
        )
        dictionary = (
            tile.planes["biomeId"].metadata["dictionary"]
            if len(tiles) == 1
            else sorted(
                {
                    identifier
                    for t in tiles
                    for identifier in t.planes["biomeId"].metadata["dictionary"]
                }
            )
        )
        dictionary_indexes = {identifier: i for i, identifier in enumerate(dictionary)}
        samples = width * height
        # The image itself is needed in every mode. Dense dictionary indexes
        # and validity arrays belong only to the optional coordinate inspectors.
        codes = [0] * samples if detailed else None
        indexes = [0] * samples if detailed else None
        pixels = bytearray(samples * 4)
        counts = Counter()
        inapplicable = 0
        colors = [
            bytes.fromhex(biome_color(identifier)[1:]) + b"\xff"
            for identifier in dictionary
        ]
        occupied = bytearray(width * height)
        for current in tiles:
            plane = current.planes["biomeId"]
            remap = [
                dictionary_indexes[identifier]
                for identifier in plane.metadata["dictionary"]
            ]
            destinations = tile_destinations(current, bounds, width, spacing)
            if any(occupied[i] for i in destinations):
                raise ValueError("Biome tiles overlap on the retained sample grid")
            for destination, index, code in zip(
                destinations,
                plane.iter_values(),
                current.planes[plane.metadata["validity"]].iter_values(),
                strict=True,
            ):
                occupied[destination] = 1
                mapped = remap[index] if code == 1 else index
                if codes is not None and indexes is not None:
                    codes[destination] = code
                    indexes[destination] = mapped
                if code == 1:
                    counts[dictionary[mapped]] += 1
                    pixels[destination * 4 : destination * 4 + 4] = colors[mapped]
                elif code == 2:
                    inapplicable += 1
        coverage = {
            "plannedSamples": samples,
            "validSamples": sum(counts.values()),
            "missingSamples": samples - sum(counts.values()) - inapplicable,
            "inapplicableSamples": inapplicable,
            "units": "retained samples",
        }
        swatches = [
            {
                "id": identifier,
                "color": biome_color(identifier),
                "samples": counts[identifier],
                "fractionOfPlannedSamples": counts[identifier] / (width * height),
            }
            for identifier in sorted(dictionary)
        ]
        legend = {
            "title": TITLE,
            "paletteVersion": VERSION,
            "policy": POLICY,
            "unknown": "transparent",
            "swatches": swatches,
            "data": "biomes.json",
        }
        if detailed_html:
            legend["report"] = "biomes.html"
        summary = {
            "schemaVersion": 1,
            "kind": "preview-surface-biomes",
            "id": tile.receipt["id"],
            "title": TITLE,
            "paletteVersion": VERSION,
            "policy": POLICY,
            "blockBounds": bounds,
            "grid": grid,
            "coverage": coverage,
            "swatches": swatches,
            "legend": legend,
            "mapDetails": map_details,
        }
        document = (
            dict(summary, dictionary=dictionary, indexes=indexes, validity=codes)
            if detailed
            else summary
        )
        output.mkdir(parents=True, exist_ok=True)
        image = output / "biomes.png"
        _write(image, _png(width, height, pixels))
        _write(
            output / "biomes.json",
            (
                json.dumps(
                    document if detailed_json else summary,
                    allow_nan=False,
                    separators=(",", ":"),
                )
                + "\n"
            ).encode("utf-8"),
        )
        if detailed_html:
            _write(
                output / "biomes.html",
                _html(document, detailed_json=detailed_json).encode("utf-8"),
            )
        return LayerResult(image, legend, coverage)


def _html(document: dict, *, detailed_json=True) -> str:
    coverage = document["coverage"]
    swatches = "".join(
        f'<tr data-id="{escape(row["id"], quote=True)}"><td>'
        f'<span class="swatch" style="background:{row["color"]}"></span>'
        f"<code>{escape(row['id'])}</code></td><td>{row['samples']}</td>"
        f"<td>{row['fractionOfPlannedSamples']:.2%}</td></tr>"
        for row in document["swatches"]
    )
    # Inline data keeps file:// use offline, with no fetch/CORS requirement.
    data = (
        json.dumps(document, allow_nan=False)
        .replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
    )
    return (
        """<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Surface biome source</title>
<style>
body{font:16px system-ui,sans-serif;margin:2rem;max-width:1000px;color:#17202a}
.map{display:block;image-rendering:pixelated;width:min(100%,768px);height:auto;
background:repeating-conic-gradient(#ddd 0% 25%,#fff 0% 50%) 0/16px 16px;cursor:crosshair}
.swatch{display:inline-block;width:1.2rem;height:1.2rem;margin-right:.6rem;vertical-align:middle}
td,th{text-align:left;padding:.3rem .8rem .3rem 0}input{font:inherit;padding:.3rem;width:min(90%,30rem)}
code{overflow-wrap:anywhere}#coordinate{min-height:3rem}
</style>
<h1>Surface biome source</h1><p>North is up; X increases east, Z increases south.
Click the map to inspect the stored ID and its quart origin. Similar colours do not imply similar biomes.</p>
<img class="map" id="map" src="biomes.png" alt="Surface biome source map">
<p id="coordinate" role="status" aria-live="polite">Select a retained sample.</p>
<p>COVERAGE</p><p>POLICY</p>
<p><a href="biomes.png">Native PNG</a> · <a href="biomes.json">Lossless IDs and coordinates</a></p>
<label for="search">Search registered ID</label><br><input id="search" type="search" placeholder="minecraft:forest">
<table><thead><tr><th>Registry ID</th><th>Samples</th><th>Planned coverage</th></tr></thead><tbody>SWATCHES</tbody></table>
<p>Palette: <code>VERSION</code>. Unknown values are transparent. Counts measure retained samples;
spacing above one leaves unsampled columns.</p>
<script type="application/json" id="data">DATA</script>
<script>
const data=JSON.parse(document.getElementById('data').textContent);
const map=document.getElementById('map');
map.addEventListener('click',event=>{
 const box=map.getBoundingClientRect();
 const u=Math.min(data.grid.width-1,Math.max(0,Math.floor((event.clientX-box.left)/box.width*data.grid.width)));
 const v=Math.min(data.grid.height-1,Math.max(0,Math.floor((event.clientY-box.top)/box.height*data.grid.height)));
 const i=v*data.grid.width+u, s=data.grid.blocksPerPixel, b=data.blockBounds;
 const x=Math.min(b.maxXExclusive-1,b.minX+u*s+Math.floor(s/2));
 const z=Math.min(b.maxZExclusive-1,b.minZ+v*s+Math.floor(s/2));
 const id=data.validity[i]===1?data.dictionary[data.indexes[i]]:
   (data.validity[i]===2?'inapplicable':'unobserved');
 document.getElementById('coordinate').textContent=
   `X ${x}, Z ${z}; quart (${Math.floor(x/4)}, ${Math.floor(z/4)}); block origin (${Math.floor(x/4)*4}, ${Math.floor(z/4)*4}): ${id}`;
});
document.getElementById('search').addEventListener('input',event=>{
 const term=event.target.value.toLowerCase();
 document.querySelectorAll('tr[data-id]').forEach(row=>row.hidden=!row.dataset.id.toLowerCase().includes(term));
});
</script></html>
""".replace(
            "COVERAGE",
            f"{coverage['validSamples']} / {coverage['plannedSamples']} valid retained samples; "
            f"{coverage['missingSamples']} unobserved; {coverage['inapplicableSamples']} inapplicable.",
        )
        .replace("POLICY", escape(document["policy"]))
        .replace("SWATCHES", swatches)
        .replace("VERSION", escape(VERSION))
        .replace("DATA", data)
        .replace(
            "Lossless IDs and coordinates",
            (
                "Lossless IDs and coordinates"
                if detailed_json
                else "Map summary and legend"
            ),
        )
    )
