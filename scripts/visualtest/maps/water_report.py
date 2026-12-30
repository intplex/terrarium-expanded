"""Local mapped-water inspection pages; overlays preserve native mask alignment."""

import json
import math
import re
from html import escape


def water_html(document: dict) -> str:
    layer = document["layer"]
    if layer not in {"coastline", "water", "water-height", "bathymetry"}:
        raise ValueError(f"Unknown water report layer: {layer}")
    grid, bounds, legend, coverage = (
        document[key] for key in ("grid", "blockBounds", "legend", "coverage")
    )
    width, height, spacing = (
        grid[key] for key in ("width", "height", "blocksPerPixel")
    )
    if any(type(value) is not int or value <= 0 for value in (width, height, spacing)):
        raise ValueError("Water report requires positive integer raster dimensions")

    def text(value):
        return escape(str(value))

    def swatches(stops, key):
        rows = []
        for stop in stops:
            color = stop["color"]
            if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
                raise ValueError("Invalid water legend colour")
            label = stop.get("label", stop[key])
            rows.append(
                f'<tr><td><span class="swatch" style="background:{color}"></span><code>{text(color)}</code></td><td>{text(label)}</td></tr>'
            )
        return "<table><tbody>" + "".join(rows) + "</tbody></table>"

    extent = bounds["maxXExclusive"] - bounds["minX"]
    regular = width - int(extent % spacing != 0)
    if regular:
        target = max(1, min(regular, width // 4))
        magnitude = 10 ** math.floor(math.log10(target))
        cells = max(
            step * magnitude for step in (1, 2, 5) if step * magnitude <= target
        )
        blocks = cells * spacing
    else:
        cells, blocks = 1, extent
    title = text(legend["title"])
    uncertainty = legend.get("uncertaintyOverlay")
    uncertainty_flags = legend.get(
        "uncertaintyFlags", (uncertainty or {}).get("flags", {})
    )
    data = (
        json.dumps(document, allow_nan=False, separators=(",", ":"))
        .replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
    )
    count_rows = "".join(
        f"<tr><td>{text(kind)}</td><td>{count}</td><td>{coverage['modelWaterTypeSampleCounts'][kind]}</td></tr>"
        for kind, count in coverage["waterTypeSampleCounts"].items()
    )
    if layer == "coastline":
        layer_legend = "<h2>Accepted ocean classification</h2>" + swatches(
            legend["coastlineSwatches"], "code"
        )
    elif layer == "water":
        layer_legend = "<h2>Mapped water types</h2>" + swatches(
            legend["waterTypeSwatches"], "type"
        )
    elif layer == "water-height":
        scale = legend["heightScale"]
        layer_legend = f"<h2>Water head · block Y</h2>{swatches(scale['stops'], 'y')}<p>Fixed effective build range Y {scale['minY']} to {scale['maxY']}. {text(scale['interpolation'])}</p>"
    else:
        layer_legend = f"<h2>Ocean depth · blocks</h2>{swatches(legend['waterDepthStops'], 'depth')}<p>{text(legend['waterInterpolation'])}</p>"
    return (
        '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
        f"<title>{title}</title>"
        """<style>
body{font:16px system-ui,sans-serif;margin:2rem;max-width:1100px;color:#18282c;line-height:1.5}
h1{margin-bottom:.3rem}h2{font-size:1.1rem}p{margin:.6rem 0}a{color:#175974}
.frame{width:min(100%,768px)}.north{font-weight:700;margin:.6rem 0}.stack{position:relative;line-height:0}
.map{display:block;width:100%;height:auto;image-rendering:pixelated;cursor:crosshair;background:repeating-conic-gradient(#ddd 0% 25%,#fff 0% 50%) 0/16px 16px}
.overlay{position:absolute;inset:0;width:100%;height:100%;pointer-events:none;image-rendering:pixelated}
.scale{border:solid;border-width:0 2px 4px;height:8px;margin-top:1rem;box-sizing:border-box}
.swatch{display:inline-block;width:1.1rem;height:1.1rem;vertical-align:middle;margin-right:.5rem;border:1px solid #999}
td,th{text-align:left;padding:.2rem 1rem .2rem 0}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f2f4f3;padding:.7rem}
.legends{display:flex;flex-wrap:wrap;gap:1rem 3rem}.legends section{max-width:33rem}#coordinate{min-height:7rem}
label{margin-right:1rem}.unknown{background:#d946b8}
</style>"""
        f"<h1>{title}</h1>"
        "<p>North is up. X increases east; Z increases south. One PNG pixel is one retained sample.</p>"
        f"<p>Block bounds: X [{bounds['minX']}, {bounds['maxXExclusive']}), Z [{bounds['minZ']}, {bounds['maxZExclusive']}) · {width} × {height} samples · sampling interval {spacing} blocks.</p>"
        '<div class="frame"><div class="north" aria-label="North points up">↑ N</div><div class="stack">'
        f'<img class="map" id="map" src="{layer}.png" width="{width}" height="{height}" alt="{title}">'
        + (
            f'<img class="overlay" id="uncertainty" src="{layer}-uncertainty.png" alt="">'
            if uncertainty
            else ""
        )
        + f'<svg class="overlay" id="edges" viewBox="0 0 {width} {height}" aria-hidden="true"></svg></div>'
        f'<div class="scale" style="width:{100 * cells / width:.8f}%" aria-hidden="true"></div><p>{blocks} blocks</p></div>'
        "<p>"
        + (
            '<label><input type="checkbox" id="show-uncertainty" checked>Show uncertainty</label>'
            if uncertainty
            else ""
        )
        + (
            '<label><input type="checkbox" id="show-edges" checked>Show observed coast edges</label>'
            if layer == "coastline"
            else ""
        )
        + "</p><p>"
        + (
            '<span class="swatch unknown"></span>Magenta overlay: incomplete or unobserved support within sampled tiles. Pending tiles remain transparent. '
            if uncertainty
            else "The uncertainty image was not generated. Source support remains recorded in the counts and inspector. "
        )
        + "Base water colours show the production model, including models with degraded source support. "
        "Pending coverage and unresolved model values are transparent. Head and depth layers also leave dry or inapplicable bands transparent.</p>"
        "<p>The PNG and its uncertainty overlay are separate aligned images. Coast outlines belong to this page and mark transitions between observed neighbouring samples, including seams. "
        "No outline is drawn around the map frame or missing tiles. At coarse spacing an edge lies between the two sample coordinates; native-resolution follow-up is needed for finer channels.</p>"
        "<p>The scale bar uses regular cells. Final cells may be clipped; spacing above one leaves unsampled columns. "
        "These are mapped surface decisions; actual fluids require Minecraft verification. Dry alone cannot establish a recovery or suppression action. "
        "RIVER includes unresolved or oversized water bodies.</p>"
        f"<p>Layer values: {coverage['validSamples']} / {coverage['plannedSamples']} samples; unobserved/unresolved: {coverage['unobservedSamples']}; inapplicable: {coverage['inapplicableSamples']}; uncertain support: {coverage['uncertainSamples']}.</p>"
        '<pre id="coordinate" role="status" aria-live="polite">Click a retained sample to inspect its numeric values, support and neighbouring coast edges.</pre>'
        f'<p><a href="{layer}.png">Native PNG</a>'
        + (
            f' · <a href="{layer}-uncertainty.png">Aligned uncertainty PNG</a>'
            if uncertainty
            else ""
        )
        + f' · <a href="{layer}.json">Layer metadata and legend</a></p>'
        + f'<div class="legends"><section>{layer_legend}<p>Palette: <code>{text(legend["paletteVersion"])}</code>.</p></section>'
        "<section><h2>Water type counts · retained samples</h2><table><thead><tr><th>Type</th><th>Supported</th><th>Model</th></tr></thead>"
        f"<tbody>{count_rows}</tbody></table><p>Supported types become unresolved when required observations or source support are missing. Model counts retain the underlying production decision. "
        "Disabled inland water is reported separately; its default support flags do not certify a source read.</p></section></div>"
        f"<details><summary>Coverage, ranges and recorded support</summary><pre>{text(json.dumps(coverage, indent=2))}</pre></details>"
        f"<details><summary>Water and coordinate conventions</summary><pre>{text(json.dumps(legend['conventions'], indent=2))}</pre></details>"
        f"<details><summary>Uncertainty flags</summary><pre>{text(json.dumps(uncertainty_flags, indent=2))}</pre></details>"
        f'<script type="application/json" id="data">{data}</script>'
        r"""<script>
const data=JSON.parse(document.getElementById('data').textContent),map=document.getElementById('map');
const uncertaintyToggle=document.getElementById('show-uncertainty');
if(uncertaintyToggle)uncertaintyToggle.addEventListener('change',event=>{document.getElementById('uncertainty').hidden=!event.target.checked;});
const edges=document.getElementById('edges');
if(data.layer==='coastline'){
 const lines=[];
 for(let v=0;v<data.grid.height;v++)for(let u=0;u<data.grid.width;u++){
  const i=v*data.grid.width+u;
  if(data.values.coastlineEastEdge[i]===1)lines.push(`M${u+1} ${v}v1`);
  if(data.values.coastlineSouthEdge[i]===1)lines.push(`M${u} ${v+1}h1`);
 }
 const path=document.createElementNS('http://www.w3.org/2000/svg','path');
 path.setAttribute('d',lines.join(''));path.setAttribute('fill','none');
 path.setAttribute('stroke',data.legend.boundaryOverlay.color);
 path.setAttribute('stroke-width',data.legend.boundaryOverlay.widthInSampleCells);edges.appendChild(path);
 document.getElementById('show-edges').addEventListener('change',event=>{edges.style.display=event.target.checked?'':'none';});
}
map.addEventListener('click',event=>{
 const box=map.getBoundingClientRect();
 const u=Math.min(data.grid.width-1,Math.max(0,Math.floor((event.clientX-box.left)/box.width*data.grid.width)));
 const v=Math.min(data.grid.height-1,Math.max(0,Math.floor((event.clientY-box.top)/box.height*data.grid.height))),i=v*data.grid.width+u;
 const rows=[`X ${data.xCoordinates[u]}, Z ${data.zCoordinates[v]}; sample (${u}, ${v})`];
 for(const [field,values]of Object.entries(data.values)){
  let value=values[i];
  if(field==='waterBodyKind'&&value!=null)value=`${value} (${data.legend.waterBodyKindCodes[value]})`;
  rows.push(`${field}: ${value==null?'unavailable / inapplicable (see validity)':value}`);
 }
 for(const [field,codes]of Object.entries(data.validity))rows.push(`${field} validity: ${codes[i]} (0 unobserved; 1 valid; 2 inapplicable)`);
 const flags=data.values.uncertaintyFlags[i];
 for(const [bit,reason]of Object.entries(data.legend.uncertaintyFlags||data.legend.uncertaintyOverlay?.flags||{}))if(flags&Number(bit))rows.push(`Uncertainty: ${reason}`);
 if(data.values.coastlineEastEdge[i]===1)rows.push(`Coast edge lies between X ${data.xCoordinates[u]} and ${data.xCoordinates[u+1]} at Z ${data.zCoordinates[v]}`);
 if(data.values.coastlineSouthEdge[i]===1)rows.push(`Coast edge lies between Z ${data.zCoordinates[v]} and ${data.zCoordinates[v+1]} at X ${data.xCoordinates[u]}`);
 document.getElementById('coordinate').textContent=rows.join('\n');
});
</script></html>"""
    )
