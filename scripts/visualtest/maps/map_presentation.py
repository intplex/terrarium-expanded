"""Small offline map cards; numeric coordinate inspectors are optional products."""

import html
from pathlib import Path
from urllib.parse import quote

from visualtest.maps.raster_pyramid import OVERVIEW_NOTE, SEMANTIC_POLICY

MAP_DETAILS = ("none", "json", "html", "all")


def validate_map_details(value):
    if value not in MAP_DETAILS:
        raise ValueError("map_details must be none, json, html or all")
    return value


def render_options(map_details, uncertainty_overlay):
    validate_map_details(map_details)
    if type(uncertainty_overlay) is not bool:
        raise ValueError("uncertainty_overlay must be a boolean")
    return {"mapDetails": map_details, "uncertaintyOverlay": uncertainty_overlay}


def observed_window(tiles):
    windows = [tile.receipt.get("sampleWindow") for tile in tiles]
    windows = [window for window in windows if window]
    if not windows:
        return None
    x0 = min(w["minColumn"] for w in windows)
    z0 = min(w["minRow"] for w in windows)
    return [
        x0,
        z0,
        max(w["maxColumnExclusive"] for w in windows) - x0,
        max(w["maxRowExclusive"] for w in windows) - z0,
    ]


STYLE = """
.map{display:inline-grid;max-width:100%;background:repeating-linear-gradient(45deg,#30353a 0 4px,#485058 4px 8px);max-width:100%}
.map img{grid-area:1/1;max-width:100%;image-rendering:pixelated}
.regional-map{width:min(100%,calc(75vh * var(--map-ratio,1)),960px);height:auto;image-rendering:pixelated;background:repeating-linear-gradient(45deg,#30353a 0 4px,#485058 4px 8px)}
.overlay{pointer-events:none}label{display:inline-block;margin:.5rem 1rem .5rem 0}.swatch{display:inline-block;width:1em;height:1em;margin-right:.4em;border:1px solid #777}
"""


def _swatches(legend, name=None):
    if name in ("height", "water-height"):
        stops = legend.get("heightScale", {}).get("stops", [])
    elif name == "coastline":
        stops = legend.get("coastlineSwatches", [])
    elif name == "bathymetry":
        stops = legend.get("waterDepthStops", [])
    elif name == "hillshade":
        stops = [
            {"label": "0 illumination", "color": "#202020"},
            {"label": "1 illumination", "color": "#ffffff"},
        ]
    elif name == "slope":
        stops = [
            {"label": "0°", "color": "#000000"},
            {"label": "90°", "color": "#ffffff"},
        ]
    elif name == "topography":
        stops = legend.get("elevationStops", []) + legend.get("waterDepthStops", [])
    else:
        stops = (
            legend.get("waterTypeSwatches")
            or legend.get("coverageSwatches")
            or legend.get("swatches")
            or legend.get("elevationStops")
            or []
        )
    items = []
    for stop in stops:
        color = stop.get("color", "")
        if (
            len(color) != 7
            or not color.startswith("#")
            or any(c not in "0123456789abcdefABCDEF" for c in color[1:])
        ):
            continue
        label = stop.get(
            "label", stop.get("id", stop.get("category", stop.get("type")))
        )
        if label is None:
            label = (
                f"Y {stop['y']}"
                if "y" in stop
                else f"{stop.get('depth', '')} blocks depth"
            )
        items.append(
            f'<span><i class="swatch" style="background:{color}"></i>{html.escape(str(label))}</span>'
        )
    return " · ".join(items)


def _url(path):
    """Encode a report-relative filesystem path before placing it in HTML."""
    return html.escape(quote(Path(path).as_posix(), safe="/.-_"), quote=True)


def map_cards(layers, *, grid=None, window=None):
    cards = []
    for number, (name, layer) in enumerate(layers.items()):
        legend, coverage = layer["legend"], layer["coverage"]
        title = legend.get("title", name)
        image_path = Path(layer["image"])
        image = _url(image_path)
        overview = _url(layer.get("overview", image_path))
        overlay = legend.get("uncertaintyOverlay")
        overlay_id = f"uncertainty-{number}"
        overlay_src = (
            _url(layer.get("overviewOverlay", image_path.parent / overlay["image"]))
            if overlay
            else None
        )
        if grid and window:
            full = f"0 0 {grid['width']} {grid['height']}"
            view = " ".join(map(str, window))
            dimensions = f'width="{grid["width"]}" height="{grid["height"]}"'
            picture = (
                f'<svg class="regional-map" style="--map-ratio:{window[2] / window[3]:.8f}" role="img" aria-label="{html.escape(title, quote=True)}" viewBox="{view}" data-observed="{view}" data-planned="{full}">'
                f'<image href="{overview}" {dimensions} preserveAspectRatio="none"/>'
            )
            if overlay_src:
                picture += f'<image id="{overlay_id}" class="overlay" style="display:none" href="{overlay_src}" {dimensions} preserveAspectRatio="none"/>'
            picture += "</svg>"
        else:
            picture = f'<span class="map"><img alt="{html.escape(title, quote=True)}" src="{overview}">'
            if overlay_src:
                picture += f'<img id="{overlay_id}" class="overlay" style="display:none" alt="Input uncertainty" src="{overlay_src}">'
            picture += "</span>"
        controls = ""
        if overlay_src:
            controls = f"<label><input type=\"checkbox\" onchange=\"document.getElementById('{overlay_id}').style.display=this.checked?'':'none'\"> Show source uncertainty</label>"
        uncertain = coverage.get("uncertainSamples", coverage.get("degradedSamples", 0))
        warning = (
            f"<p>{uncertain:,} samples have uncertain or unavailable source support. Model colours do not establish supported geography.</p>"
            if uncertain
            else ""
        )
        links = [f'<a href="{image}">PNG</a>']
        if layer.get("imageLabel"):
            links = [f'<a href="{image}">{html.escape(layer["imageLabel"])}</a>']
        if overlay:
            native_overlay = _url(image_path.parent / overlay["image"])
            links.append(f'<a href="{native_overlay}">Uncertainty PNG</a>')
        for key, label in (
            ("data", "Map metadata"),
            ("report", "Coordinate inspector"),
        ):
            if legend.get(key):
                href = _url(image_path.parent / legend[key])
                links.append(f'<a href="{href}">{label}</a>')
        cards.append(
            f"<section><h2>{html.escape(title)}</h2>{controls}<div>{picture}</div>"
            f"<p>{coverage['validSamples']:,} / {coverage['plannedSamples']:,} valid retained samples. {' · '.join(links)}</p>"
            f"<p>{_swatches(legend, name)}</p>{warning}"
            + (
                f"<p>{html.escape(OVERVIEW_NOTE)}</p>"
                if layer.get("overviewPolicy") == SEMANTIC_POLICY
                else "<p>Topography colors are averaged from the same retained surface at every zoom.</p>"
                if layer.get("levelPolicy") == "continuous-area"
                else ""
            )
            + "</section>"
        )
    return "".join(cards)


def planned_area_control(window, grid):
    if not window or not grid or window == [0, 0, grid["width"], grid["height"]]:
        return ""
    return (
        "<p>Map view is fitted to sampled tiles; gaps inside that extent remain unobserved.</p>"
        "<label><input type=\"checkbox\" onchange=\"document.querySelectorAll('.regional-map').forEach(m=>{const b=this.checked?m.dataset.planned:m.dataset.observed;m.setAttribute('viewBox',b);const d=b.split(' ').map(Number);m.style.setProperty('--map-ratio',d[2]/d[3])})\"> Show entire planned area</label>"
    )
