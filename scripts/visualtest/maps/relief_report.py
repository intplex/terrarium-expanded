"""Standalone relief pages; annotations never alter aligned raster pixels."""

import json
import math
import re
from html import escape


def relief_html(document: dict) -> str:
    """Render a local, dependency-free map page from retained relief values."""
    layer = document["layer"]
    if layer not in {"topography", "height", "hillshade", "slope"}:
        raise ValueError(f"Unknown relief report layer: {layer}")
    grid, bounds = document["grid"], document["blockBounds"]
    width, height, spacing = (
        grid["width"],
        grid["height"],
        grid["blocksPerPixel"],
    )
    if any(type(value) is not int or value <= 0 for value in (width, height, spacing)):
        raise ValueError("Relief report requires positive integer raster dimensions")
    legend, coverage = document["legend"], document["coverage"]
    title = escape(str(legend.get("title", layer.title())))
    json_label = (
        "Numeric values and legend"
        if document.get("mapDetails", "all") in ("json", "all")
        else "Map summary and legend"
    )

    def text(value):
        return escape(str(value))

    def stops_table(stops, coordinate, label):
        if not stops:
            return ""
        if not all(isinstance(stop, dict) and coordinate in stop for stop in stops):
            return f"<pre>{text(json.dumps(stops, indent=2, allow_nan=False))}</pre>"
        rows = []
        for stop in stops:
            color = stop.get("color", "")
            swatch = ""
            if isinstance(color, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", color):
                swatch = f'<span class="swatch" style="background:{color}"></span>'
            rows.append(
                f"<tr><td>{text(stop[coordinate])}</td>"
                f"<td>{swatch}<code>{text(color)}</code></td></tr>"
            )
        return (
            f"<table><thead><tr><th>{text(label)}</th><th>Colour</th></tr></thead>"
            f"<tbody>{''.join(rows)}</tbody></table>"
        )

    # Place the bar over whole regular cells. A clipped final cell has the same
    # PNG width as other cells, so exclude it from an otherwise uniform scale.
    extent_x = bounds["maxXExclusive"] - bounds["minX"]
    regular_cells = width - int(extent_x % spacing != 0)
    if regular_cells:
        target_cells = max(1, min(regular_cells, width // 4))
        magnitude = 10 ** math.floor(math.log10(target_cells))
        bar_cells = max(
            step * magnitude for step in (1, 2, 5) if step * magnitude <= target_cells
        )
        bar_blocks = bar_cells * spacing
    else:
        bar_cells, bar_blocks = 1, extent_x
    bar_percent = bar_cells / width * 100

    scale = legend.get("heightScale", {})
    height_legend = ""
    if scale:
        height_legend = (
            '<section><h2>Height · block Y</h2><div class="ramp grayscale"></div>'
            f"<p>Y {text(scale.get('minY'))} to {text(scale.get('maxY'))}. "
            f"{text(scale.get('interpolation', ''))}</p>"
            f"{stops_table(scale.get('stops', []), 'y', 'Block Y')}</section>"
        )
    elevation_legend = ""
    if legend.get("elevationStops"):
        elevation_legend = (
            "<section><h2>Land elevation · block Y</h2>"
            f"{stops_table(legend['elevationStops'], 'y', 'Block Y')}</section>"
        )
    water_legend = ""
    if legend.get("waterDepthStops"):
        water_legend = (
            "<section><h2>Mapped water depth · blocks</h2>"
            f"{stops_table(legend['waterDepthStops'], 'depth', 'Depth (blocks)')}"
            f"<p>Palette: <code>{text(legend.get('waterPaletteVersion', ''))}</code>. "
            f"{text(legend.get('waterInterpolation', ''))}</p></section>"
        )
    conventions = legend.get("conventions", "")
    if isinstance(conventions, (dict, list)):
        conventions = json.dumps(conventions, indent=2, allow_nan=False)

    # Inline JSON keeps file:// use independent of fetch/CORS. Escape markup
    # delimiters even inside JSON strings so a field cannot close the script.
    data = (
        json.dumps(document, allow_nan=False, separators=(",", ":"))
        .replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
    )
    return (
        """<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
"""
        f"<title>{title}</title>"
        """
<style>
body{font:16px system-ui,sans-serif;margin:2rem;max-width:1100px;color:#18282c;line-height:1.5}
h1{margin-bottom:.3rem}h2{font-size:1.1rem}p{margin:.6rem 0}
.frame{width:min(100%,768px)}.north{font-weight:700;margin:.6rem 0}
.map{display:block;width:100%;height:auto;image-rendering:pixelated;cursor:crosshair;
background:repeating-conic-gradient(#ddd 0% 25%,#fff 0% 50%) 0/16px 16px}
.scale{border-left:2px solid;border-right:2px solid;border-bottom:4px solid;height:8px;margin-top:1rem;box-sizing:border-box}
.key,.swatch{display:inline-block;width:1.1rem;height:1.1rem;vertical-align:middle;margin-right:.5rem;border:1px solid #999}
.key{background:repeating-conic-gradient(#ddd 0% 25%,#fff 0% 50%) 0/8px 8px}
.legends{display:flex;flex-wrap:wrap;gap:1rem 3rem}.legends section{min-width:180px;max-width:28rem}
.ramp{height:18px;width:220px;max-width:100%;border:1px solid #999}
.grayscale{background:linear-gradient(90deg,#000,#fff)}
.hillshade{background:linear-gradient(90deg,#202020,#fff)}
td,th{text-align:left;padding:.2rem .8rem .2rem 0}code,pre{overflow-wrap:anywhere}
pre{white-space:pre-wrap;background:#f2f4f3;padding:.7rem}
#coordinate{min-height:6rem}a{color:#175974}
</style>
"""
        f"<h1>{title}</h1>"
        "<p>North is up. X increases east; Z increases south. One PNG pixel is one retained sample.</p>"
        f"<p>Block bounds: X [{text(bounds['minX'])}, {text(bounds['maxXExclusive'])}), "
        f"Z [{text(bounds['minZ'])}, {text(bounds['maxZExclusive'])}) · "
        f"{width} × {height} samples · sampling interval {spacing} blocks.</p>"
        '<div class="frame"><div class="north" aria-label="North points up">↑ N</div>'
        f'<img class="map" id="map" src="{layer}.png" width="{width}" height="{height}" alt="{title}">'
        f'<div class="scale" style="width:{bar_percent:.8f}%" aria-hidden="true"></div>'
        f"<p>{bar_blocks} blocks</p></div>"
        "<p>The scale bar uses regular sample cells. The last row or column may be clipped to the bounds. "
        "Spacing above one leaves unsampled columns.</p>"
        '<p><span class="key" aria-hidden="true"></span>Transparent pixels: unavailable layer values. '
        "The checkerboard belongs to this page; it is absent from the raw PNG.</p>"
        f"<p>Layer coverage: {text(coverage.get('validSamples', 0))} / "
        f"{text(coverage.get('plannedSamples', width * height))} retained samples. "
        f"Known ground: {text(coverage.get('groundValidSamples', 0))}; "
        f"available relief: {text(coverage.get('reliefValidSamples', 0))}; "
        f"known ground without relief: {text(coverage.get('groundWithoutReliefSamples', 0))}.</p>"
        "<p>Valid topography keeps its base colour where relief is unavailable. Mapped water colours show "
        "depth without hillshading the water surface.</p>"
        '<pre id="coordinate" role="status" aria-live="polite">Click a retained sample to inspect its stored values.</pre>'
        f'<p><a href="{layer}.png">Native PNG</a> · <a href="{layer}.json">{json_label}</a></p>'
        '<div class="legends">'
        f"{height_legend}{elevation_legend}{water_legend}"
        '<section><h2>Slope · degrees</h2><div class="ramp grayscale"></div>'
        "<p>Black = 0°; white = 90°. Linear display. Slope = degrees(atan(hypot(dx, dz))).</p></section>"
        '<section><h2>Hillshade · illumination</h2><div class="ramp hillshade"></div>'
        "<p>Gray 32 = 0; gray 255 = 1. Display gray = 32 + floor(223 × illumination + 0.5). "
        "Northwest light: azimuth 315°, altitude 45°, vertical scale 1.</p></section>"
        "</div>"
        f"<p>Palette: <code>{text(legend.get('paletteVersion', ''))}</code>. "
        f"{text(legend.get('interpolation', ''))}</p>"
        f"<details><summary>Coordinate and derivative conventions</summary><pre>{text(conventions)}</pre></details>"
        f'<script type="application/json" id="data">{data}</script>'
        r"""
<script>
const data=JSON.parse(document.getElementById('data').textContent);
const map=document.getElementById('map');
map.addEventListener('click',event=>{
 const box=map.getBoundingClientRect();
 const u=Math.min(data.grid.width-1,Math.max(0,Math.floor((event.clientX-box.left)/box.width*data.grid.width)));
 const v=Math.min(data.grid.height-1,Math.max(0,Math.floor((event.clientY-box.top)/box.height*data.grid.height)));
 const i=v*data.grid.width+u, s=data.grid.blocksPerPixel, b=data.blockBounds;
 const x=data.xCoordinates?.[u]??Math.min(b.maxXExclusive-1,b.minX+u*s+Math.floor(s/2));
 const z=data.zCoordinates?.[v]??Math.min(b.maxZExclusive-1,b.minZ+v*s+Math.floor(s/2));
 const names={effectiveSolidTopY:'Effective solid top Y',terrainY:'Terrain Y (before mapped bed)',
  dx:'East derivative (blocks/block)',dz:'South derivative (blocks/block)',slopeDegrees:'Slope (degrees)',
  hillshade:'Hillshade (0..1)',mappedWaterSurfaceY:'Mapped water candidate Y',
  displayedWaterSurfaceY:'Displayed eligible water Y',displayedWaterDepth:'Displayed water depth (blocks)'};
 const rows=[`X ${x}, Z ${z}; sample (${u}, ${v})`];
 for(const [field,label] of Object.entries(names)){
  const value=data.values?.[field]?.[i];
  rows.push(`${label}: ${value==null?'unavailable':value}`);
 }
 document.getElementById('coordinate').textContent=rows.join('\n');
});
</script></html>
"""
    )
