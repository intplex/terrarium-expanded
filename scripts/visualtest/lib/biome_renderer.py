"""Offline surface-source biome map, legend and coordinate-linked ID inspection."""

from collections import Counter
from html import escape
import json
from pathlib import Path
import struct
import zlib

from biome_palette import VERSION, biome_color
from preview_bundle import VerifiedTile

TITLE = "Surface biome source"
POLICY = (
    "Production surface source at floorDiv(x,4), floorDiv(z,4), using the "
    "quart-cell block origin. No underground delegation or block-level biome "
    "blending. A generated chunk can select a different biome at its sampled "
    "height or near a blended boundary."
)


def _write(path: Path, content: bytes) -> None:
    with path.open("xb") as stream:
        stream.write(content)


def _chunk(kind: bytes, content: bytes) -> bytes:
    return (
        struct.pack(">I", len(content))
        + kind
        + content
        + struct.pack(">I", zlib.crc32(kind + content) & 0xFFFFFFFF)
    )


def _png(width: int, height: int, pixels: bytes) -> bytes:
    stride = width * 4
    rows = b"".join(
        b"\0" + pixels[offset : offset + stride]
        for offset in range(0, len(pixels), stride)
    )
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
        + _chunk(b"IDAT", zlib.compress(rows))
        + _chunk(b"IEND", b"")
    )


class SurfaceBiomeRenderer:
    def render(self, tile: VerifiedTile, output: Path):
        from preview_layers import LayerResult

        if "biomeId" not in tile.planes:
            raise ValueError(
                "Surface biome source requires a stored biomeId plane. "
                "Create a new preview with --layers biomes; rendering never "
                "loads registry data or starts a producer."
            )
        plane = tile.planes["biomeId"]
        dictionary = plane.metadata["dictionary"]
        grid = tile.receipt["grid"]
        width, height = grid["width"], grid["height"]
        codes = list(tile.planes[plane.metadata["validity"]].iter_values())
        indexes = list(plane.iter_values())
        counts = Counter()
        pixels = bytearray()
        colors = [biome_color(identifier) for identifier in dictionary]
        for index, code in zip(indexes, codes, strict=True):
            if code == 1:
                counts[dictionary[index]] += 1
                pixels.extend(bytes.fromhex(colors[index][1:]) + b"\xff")
            else:
                pixels.extend(b"\0\0\0\0")
        coverage = {
            "plannedSamples": width * height,
            "validSamples": sum(counts.values()),
            "missingSamples": codes.count(0),
            "inapplicableSamples": codes.count(2),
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
        document = {
            "schemaVersion": 1,
            "kind": "preview-surface-biomes",
            "id": tile.receipt["id"],
            "title": TITLE,
            "paletteVersion": VERSION,
            "policy": POLICY,
            "blockBounds": tile.receipt["blockBounds"],
            "grid": grid,
            "dictionary": dictionary,
            "indexes": indexes,
            "validity": codes,
            "coverage": coverage,
            "swatches": swatches,
        }
        output.mkdir(parents=True, exist_ok=True)
        image = output / "biomes.png"
        _write(image, _png(width, height, pixels))
        _write(
            output / "biomes.json",
            (json.dumps(document, indent=2, allow_nan=False) + "\n").encode("utf-8"),
        )
        _write(output / "biomes.html", _html(document).encode("utf-8"))
        legend = {
            "title": TITLE,
            "paletteVersion": VERSION,
            "policy": POLICY,
            "unknown": "transparent",
            "swatches": swatches,
            "report": "biomes.html",
            "data": "biomes.json",
        }
        return LayerResult(image, legend, coverage)


def _html(document: dict) -> str:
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
    )
