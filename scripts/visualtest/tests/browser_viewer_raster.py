"""Browser assertions for dense coordinates, blended levels and resource limits."""

import base64
import gzip
import json
import math

from visualtest.maps.survey_png import _decode
from visualtest.tests.browser_viewer_data import MAX_BYTES, local_file


def _require(condition, explanation):
    if not condition:
        raise AssertionError(explanation)


def _state(page):
    return page.evaluate("window.TerrainMapViewer.getState()")


def _settled(page):
    for _ in range(2):
        page.evaluate(
            "() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))"
        )
        page.wait_for_function(
            "() => {const s=window.TerrainMapViewer.getState(); return "
            "s.pyramidLevels[0]?.length && s.activeImageLoads===0 && s.pendingImageLoads===0;}"
        )


def _pixel(page, column, row):
    canvas = page.locator("#tv-map-0")
    canvas.scroll_into_view_if_needed()
    box, state = canvas.bounding_box(), _state(page)
    x = box["x"] + box["width"] / 2 + (column - state["centre"][0]) * state["scale"]
    y = box["y"] + box["height"] / 2 + (row - state["centre"][1]) * state["scale"]
    # file:// images intentionally taint canvas readback; screenshot acceptance
    # needs neither relaxed browser flags nor a local HTTP server.
    _, _, rgba = _decode(
        page.screenshot(
            clip={"x": math.floor(x), "y": math.floor(y), "width": 1, "height": 1}
        )
    )
    return list(rgba)


def _source_pixel(root, layer, level_number, column, row):
    level = next(item for item in layer["levels"] if item["level"] == level_number)
    factor, edge = 2**level_number, level["tileSize"]
    column, row = math.floor(column / factor), math.floor(row / factor)
    path = level["template"].format(
        level=level_number, column=column // edge, row=row // edge
    )
    width, _, pixels = _decode(local_file(root, path).read_bytes())
    offset = ((row % edge) * width + column % edge) * 4
    return pixels[offset : offset + 4]


def check_image_navigation(page, manifest):
    _settled(page)
    page.locator("#tv-reset").click()
    initial = _state(page)
    canvas = page.locator("#tv-map-0")
    canvas.hover()
    page.mouse.wheel(0, 120)
    page.wait_for_function(
        "s => TerrainMapViewer.getState().scale < s", arg=initial["scale"]
    )
    page.locator("#tv-zoom-in").click()
    canvas.hover()
    box = canvas.bounding_box()
    page.mouse.down()
    page.mouse.move(
        box["x"] + box["width"] * 0.65, box["y"] + box["height"] / 2, steps=4
    )
    page.mouse.up()
    moved = _state(page)
    _require(moved["centre"] != initial["centre"], "Drag did not pan the export")
    page.locator("#tv-reset").click()
    _require(_state(page)["centre"] == initial["centre"], "Reset failed")
    grid = manifest["grid"]
    last = [grid["width"] - 1, grid["height"] - 1]
    bounds = manifest["blockBounds"]
    page.evaluate(
        "([x,z])=>TerrainMapViewer.navigate(x,z)",
        [bounds["maxXExclusive"] - 1, bounds["maxZExclusive"] - 1],
    )
    for layer in manifest["layers"]:
        page.locator("#tv-layer-primary").select_option(layer["id"])
        _settled(page)
        state = _state(page)
        _require(state["selected"] == last, "Layer change lost the clipped edge cell")
        _require(
            not state["imageFailures"] and not state["activeDataScripts"],
            "Image load failed",
        )
    _require(not page.locator(".tv-values tr").count(), "PNG supplied numeric values")
    return ["image-wheel-zoom-drag-reset", "image-cell-and-layer-navigation"]


def check_raster_contract(page, report, manifest):
    continuous = next(
        (
            layer
            for layer in manifest["layers"]
            if layer.get("levelPolicy") == "continuous-area"
        ),
        None,
    )
    if continuous is None or manifest["id"] != "synthetic-dense-zoom":
        return []
    _require(
        manifest["grid"]["blocksPerPixel"] == 1, "Dense viewer lost its block grid"
    )
    page.locator("#tv-linked").uncheck()
    if page.locator("#tv-uncertainty").is_visible():
        page.locator("#tv-uncertainty").uncheck()
    for column, owner in ((256, "west"), (257, "east")):
        page.evaluate("column => window.TerrainMapViewer.pinCell(column,1)", column)
        page.wait_for_function(
            "window.TerrainMapViewer.getState().activeDataScripts===0"
        )
        text = page.locator(".tv-evidence").inner_text()
        _require(
            f"Synthetic {owner} owner" in text,
            "A stitched numeric pack selected another block's owner evidence",
        )
    page.evaluate("id => window.TerrainMapViewer.setLayer(id)", continuous["id"])
    expected = [
        manifest["blockBounds"]["minX"] + 112,
        manifest["blockBounds"]["minZ"] + 304,
    ]
    page.evaluate("([x,z]) => window.TerrainMapViewer.navigate(x,z)", expected)
    page.wait_for_function("window.TerrainMapViewer.getState().activeDataScripts===0")
    selected = _state(page)["sampledPosition"]
    _require(
        selected == expected,
        "Dense numeric coordinates do not identify the exact block",
    )
    for scale in (1.01, 1.0, 0.99, 0.75, 0.5001, 0.5, 0.4999, 0.25, 0.125):
        page.evaluate("scale => window.TerrainMapViewer.setZoom(scale)", scale)
        _settled(page)
        current = _state(page)
        _require(
            not current["imageFailures"],
            "An explicitly absent raster tile was requested as an image",
        )
        _require(
            current["sampledPosition"] == selected,
            "A level change moved the pinned numeric block",
        )
        choices = current["levelBlends"][0][0]
        _require(
            current["viewportSurfaces"] == len(choices),
            "Blended pyramid levels must retain separate viewport surfaces",
        )
        desired = max(0, math.log2(1 / scale))
        _require(
            [value["level"] for value in choices]
            == sorted({math.floor(desired), math.ceil(desired)}),
            "Continuous LOD selection is not the adjacent world-aligned pair",
        )
        _require(
            abs(sum(value["weight"] for value in choices) - 1) < 1e-9,
            "LOD blend weights do not sum to one",
        )
        _require(
            current["imageCacheEntries"] <= 64 and current["activeImageLoads"] <= 8,
            "Raster loads or retained images exceed their bounds",
        )
        _require(
            current["viewportSurfacePixels"] <= current["viewportSurfaces"] * 2048**2,
            "A persistent viewport surface exceeds its pixel budget",
        )
    page.locator("#tv-unpin").click()
    page.evaluate("() => window.TerrainMapViewer.setZoom(0.75)")
    _settled(page)
    before = _state(page)["levelBlends"][0][0]
    page.locator("#tv-linked").check()
    _settled(page)
    _require(
        _state(page)["levelBlends"][0][0] == before,
        "Opening the linked pane changed raster resolution",
    )
    page.locator("#tv-linked").uncheck()
    _settled(page)
    expected_capture = page.locator("#tv-map-0").screenshot()
    for other_scale in (1.01, 0.4999):
        page.evaluate("scale => window.TerrainMapViewer.setZoom(scale)", other_scale)
        _settled(page)
        page.evaluate("() => window.TerrainMapViewer.setZoom(0.75)")
        _settled(page)
        _require(
            page.locator("#tv-map-0").screenshot() == expected_capture,
            "A settled LOD composite changed after its image-cache loading order changed",
        )
    current = _state(page)
    column, row = (
        current["centre"][0] + 19 / current["scale"],
        current["centre"][1] + 23 / current["scale"],
    )
    choices = current["levelBlends"][0][0]
    sources = [
        (
            _source_pixel(report.parent, continuous, item["level"], column, row),
            item["weight"],
        )
        for item in choices
    ]
    expected_rgba = [
        round(sum(pixel[channel] * weight for pixel, weight in sources))
        for channel in range(4)
    ]
    actual = _pixel(page, column, row)
    _require(
        all(abs(a - b) <= 2 for a, b in zip(actual, expected_rgba, strict=True)),
        f"Premultiplied LOD blend darkened or shifted a native footprint: {actual} != {expected_rgba}",
    )
    water = next(layer for layer in manifest["layers"] if layer["id"] == "water")
    page.evaluate("id => window.TerrainMapViewer.setLayer(id)", water["id"])
    for scale in (1.0, 0.99, 0.75, 0.5, 0.4999, 0.25, 0.125):
        page.evaluate("scale => window.TerrainMapViewer.setZoom(scale)", scale)
        _settled(page)
        level = _state(page)["levelBlends"][0][0]
        _require(
            level == [{"level": max(0, math.ceil(math.log2(1 / scale))), "weight": 1}],
            "Categorical water was blended or selected by cache pressure",
        )
        for column, row in ((112.5, 304.5), (368.5, 112.5), (240.5, 220.5)):
            expected_pixel = list(
                _source_pixel(report.parent, water, level[0]["level"], column, row)
            )
            actual_pixel = _pixel(page, column, row)
            _require(
                actual_pixel == expected_pixel,
                f"Water at {column},{row}, scale {scale}: {actual_pixel} != {expected_pixel}",
            )
    return [
        "dense-native-block-coordinates",
        "stitched-numeric-pack-owner-boundary",
        "continuous-adjacent-lod-premultiplied-blend",
        "independent-lod-surfaces-and-deterministic-captures",
        "cache-independent-resolution-and-bounded-surfaces",
        "world-anchored-water-and-dry-gap",
    ]


def check_sampled_contract(page, manifest):
    if manifest.get("samplePercent", 100) >= 100:
        return []
    text = page.locator("#terrain-viewer .tv-warning").inner_text()
    _require(
        "Sampled estimate" in text
        and "observed samples" in text
        and "Unselected" in text,
        "Partial sampling has no clear estimate/unobserved explanation",
    )
    if manifest["id"] != "synthetic-sampled-zoom":
        return ["partial-sampling-estimate-label"]
    bounds = manifest["blockBounds"]
    point = [bounds["minX"] + 113, bounds["minZ"] + 305]
    page.evaluate("([x,z])=>window.TerrainMapViewer.navigate(x,z)", point)
    page.wait_for_function("window.TerrainMapViewer.getState().activeDataScripts===0")
    for zoom in (0.99, 0.75, 0.5, 0.125, 1, 4):
        page.evaluate("zoom=>window.TerrainMapViewer.setZoom(zoom)", zoom)
        _settled(page)
        _require(
            page.locator('[data-field="terrainY"]').inner_text() == "Unobserved",
            "A zoom level invented a value at an unselected block",
        )
        current = _state(page)
        _require(
            current["sampledPosition"] == point and current["samplePercent"] == 25,
            "Partial sampling moved its block coordinates or changed rate at another zoom",
        )
        _require(
            not current["imageFailures"],
            "An explicitly absent raster tile was requested as an image",
        )
        _require(
            current["samplingSeed"] == manifest["samplingSeed"],
            "The retained sample seed changed",
        )
    observed = [bounds["minX"] + 112, bounds["minZ"] + 304]
    page.evaluate("([x,z])=>window.TerrainMapViewer.navigate(x,z)", observed)
    page.wait_for_function("window.TerrainMapViewer.getState().activeDataScripts===0")
    _require(
        page.locator('[data-field="terrainY"]').inner_text() == "10",
        "The retained selected block became unavailable",
    )
    return [
        "partial-sampling-estimate-label",
        "fixed-sampled-mask-and-unobserved-blocks-at-all-zooms",
        "sparse-image-inventory-preserves-unknown-footprints",
    ]


def check_packed_failures(browser, report, manifest):
    if not manifest["dataTiles"]:
        return []
    first = manifest["dataTiles"][0]
    if (
        not local_file(report.parent, first["path"])
        .read_text("utf-8")
        .startswith("TerrainViewerPackedData(")
    ):
        return []
    bomb = base64.b64encode(gzip.compress(b" " * (MAX_BYTES + 1), mtime=0)).decode(
        "ascii"
    )
    cases = (
        (
            "missing-local-gzip-capability",
            "Object.defineProperty(window,'DecompressionStream',{value:undefined});",
            "DecompressionStream is unavailable",
        ),
        (
            "bounded-local-gzip-inflation",
            """encoded => {
          Object.defineProperty(window,'TerrainViewerPackedData',{
            get(){return this._packedNumeric;},
            set(callback){this._packedNumeric=(id)=>callback(id,encoded);}
          });
        }""",
            "inflated-byte limit",
        ),
    )
    checks = []
    for label, setup, message in cases:
        context = browser.new_context(viewport={"width": 1000, "height": 800})
        context.add_init_script(
            f"({setup})({json.dumps(bomb)})" if "encoded =>" in setup else setup
        )
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(report.as_uri(), wait_until="load")
        page.wait_for_function("Boolean(window.TerrainMapViewer)")
        page.evaluate(
            "([column,row])=>window.TerrainMapViewer.pinCell(column,row)",
            first["window"][:2],
        )
        page.wait_for_function(
            "message => document.querySelector('#tv-sample-status').textContent.includes(message)",
            arg=message,
        )
        _require(
            _state(page)["activeDataScripts"] == 0
            and _state(page)["activeDataDecompressions"] == 0,
            "A rejected numeric script retained an active decompression",
        )
        _settled(page)
        _require(not errors, f"Packed numeric fallback caused a script error: {errors}")
        checks.append(label)
        context.close()
    return checks
