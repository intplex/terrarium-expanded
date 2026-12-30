"""Opt-in Chromium acceptance of an existing offline terrain report.

Requires development-only ``playwright`` and an installed Chromium browser.
Opens file:// directly without unrestricted file access or a terrain producer.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse

from visualtest.tests.browser_viewer_data import local_file, numeric_pack
from visualtest.tests.browser_viewer_fixtures import (
    build_dense_zoom_fixture,
    build_image_fixtures,
)
from visualtest.tests.browser_viewer_raster import (
    check_image_navigation,
    check_packed_failures,
    check_raster_contract,
    check_sampled_contract,
)


class ManifestParser(HTMLParser):
    def __init__(self, document):
        super().__init__()
        self.inside = False
        self.text = ""
        self.feed(document)

    def handle_starttag(self, tag, attributes):
        if tag == "script":
            self.inside = dict(attributes).get("id") == "terrain-viewer-manifest"

    def handle_endtag(self, tag):
        if tag == "script":
            self.inside = False

    def handle_data(self, data):
        if self.inside:
            self.text += data


def sample_position(manifest, column, row):
    bounds, grid = manifest["blockBounds"], manifest["grid"]
    spacing = grid["blocksPerPixel"]
    x = min(
        bounds["maxXExclusive"] - 1, bounds["minX"] + column * spacing + spacing // 2
    )
    if manifest.get("wrapX"):
        span = 256 * 2 ** manifest["zoom"]
        x = (x + span // 2) % span - span // 2
    return (
        x,
        min(bounds["maxZExclusive"] - 1, bounds["minZ"] + row * spacing + spacing // 2),
    )


def choose_cell(root, manifest):
    for record in reversed(manifest["dataTiles"]):
        payload = numeric_pack(root, record)
        terrain = payload["fields"].get("terrainY")
        if terrain is None:
            continue
        indexes = [i for i, code in enumerate(terrain["validity"]) if code == 1]
        if indexes:
            index = indexes[-1]
            x0, z0, width, _ = record["window"]
            return x0 + index % width, z0 + index // width, terrain["values"][index]
    return None


def require(condition, explanation):
    if not condition:
        raise AssertionError(explanation)


def state(page):
    return page.evaluate("window.TerrainMapViewer.getState()")


def build_fixtures(directory):
    """Make retained synthetic CI cases using the maintained numeric fixtures."""
    import visualtest.tests.test_regional_render as fixtures
    from visualtest.maps.map_presentation import observed_window
    from visualtest.maps.map_viewer import write_viewer
    from visualtest.maps.preview_layers import render_regional_layers
    from visualtest.previews.controller import _layer_records, _write_report

    directory = directory.resolve()
    directory.mkdir(parents=True, exist_ok=False)
    fixture = fixtures.RegionalRenderTests()
    fixture.setUp()
    reports = []
    try:
        fixture.root = directory / "numeric inputs"
        fixture.root.mkdir()
        fixture.scenario = fixture.root / "scenario.json"
        fixtures.write_json(
            fixture.scenario,
            {"seed": "9007199254740993", "settings": {"base": "server-earth"}},
        )
        cases = [
            ("cache report", fixtures.bounds(-151, -149, 150, 152), 1, None),
            (
                "clipped boundary report",
                fixtures.bounds(-5, -3, 5, 4),
                4,
                [fixtures.bounds(-5, -3, 0, 4), fixtures.bounds(0, -3, 5, 4)],
            ),
            (
                "partial report",
                fixtures.bounds(-21, -19, 39, 45),
                4,
                [fixtures.bounds(-21, -19, 11, 13)],
            ),
            ("empty report", fixtures.bounds(-5, -3, 5, 4), 4, []),
        ]
        for number, (name, bounds, spacing, owners) in enumerate(cases):
            fixture.bounds = bounds
            owners = [bounds] if owners is None else owners
            tiles = [
                fixture.tile(
                    f"case-{number}/owner-{i}", owner, spacing, reverse=bool(i % 2)
                )
                for i, owner in enumerate(owners)
            ]
            width = (bounds["maxXExclusive"] - bounds["minX"] + spacing - 1) // spacing
            height = (bounds["maxZExclusive"] - bounds["minZ"] + spacing - 1) // spacing
            grid = {"width": width, "height": height, "blocksPerPixel": spacing}
            if tiles:
                grid = tiles[0].receipt["globalGrid"]
            output = directory / name
            output.mkdir()
            names = ("topography", "height", "water", "biomes", "quality")
            layers = _layer_records(
                render_regional_layers(
                    tiles, output / "images", names, bounds, map_details="none"
                ),
                output,
            )
            completed = sum(tile.planes["terrainY"].samples for tile in tiles)
            coverage = {
                "plannedSamples": width * height,
                "completedSamples": completed,
                "validSamples": completed,
                "missingSamples": width * height - completed,
            }
            viewer = write_viewer(
                output,
                f"synthetic-viewer-case-{number}",
                tiles,
                layers,
                bounds=bounds,
                grid=grid,
                coverage=coverage,
                window=observed_window(tiles),
                title=f"Synthetic CI fixture: {name}",
                evidence_root=fixture.root,
            )
            _write_report(
                output,
                "Synthetic numeric fixture; not measured production geography",
                layers,
                viewer,
            )
            reports.append(output / "report.html")
        reports.append(build_dense_zoom_fixture(directory / "dense zoom report"))
        reports.append(
            build_dense_zoom_fixture(
                directory / "sampled zoom report", sample_percent=25
            )
        )
        reports.extend(build_image_fixtures(directory))
        fixtures.write_json(
            directory / "fixtures.json",
            {
                "schemaVersion": 1,
                "kind": "preview-map-viewer-browser-fixtures",
                "synthetic": True,
                "worldCreated": False,
                "reports": [path.relative_to(directory).as_posix() for path in reports],
            },
        )
    finally:
        fixture.doCleanups()
    return reports


def wait_for_cell(page, column, row):
    page.wait_for_function(
        "([c,r]) => {const v=window.TerrainMapViewer.getState(); "
        "return v.selected && v.selected[0]===c && v.selected[1]===r "
        "&& v.activeDataScripts===0 && v.queuedDataScripts===0;}",
        arg=[column, row],
    )


def check_edge_pixels(page, report, manifest):
    """Compare actual browser composition with opaque level-zero edge pixels."""
    from visualtest.maps.survey_png import _decode

    records = manifest["dataTiles"]
    if not manifest["layers"] or not (records or manifest.get("imageOnly")):
        return 0
    width = manifest["grid"]["width"]
    if manifest.get("imageOnly"):
        records = [{"window": [0, 0, width, manifest["grid"]["height"]]}]
    first = min(
        records, key=lambda record: record["window"][1] * width + record["window"][0]
    )
    last = max(
        records,
        key=lambda record: (record["window"][1] + record["window"][3] - 1) * width
        + record["window"][0]
        + record["window"][2]
        - 1,
    )
    corners = [
        first["window"][:2],
        [
            last["window"][0] + last["window"][2] - 1,
            last["window"][1] + last["window"][3] - 1,
        ],
    ]
    layer = manifest["layers"][0]
    page.locator("#tv-layer-primary").select_option(layer["id"])
    if page.locator("#tv-uncertainty").is_visible():
        page.locator("#tv-uncertainty").uncheck()
    level = next(value for value in layer["levels"] if value["level"] == 0)
    size = level["tileSize"]
    present = (
        {tuple(value) for value in level["presentTiles"]}
        if "presentTiles" in level
        else None
    )
    checked = 0
    for column, row in corners:
        if present is not None and (column // size, row // size) not in present:
            continue
        relative = level["template"].format(
            level=0, column=column // size, row=row // size
        )
        path = local_file(report.parent, relative)
        repeat = level.get("pixelScale", 1)
        if "pixelScale" in level:
            from visualtest.maps.map_viewer import _read_rgba
            from visualtest.previews.regional.layout import MAX_OVERVIEW_PIXELS

            tile_width = width * repeat
            height = manifest["grid"]["height"] * repeat
            require(0 < tile_width * height <= MAX_OVERVIEW_PIXELS, "Oversize export")
            pixels = _read_rgba(path, tile_width, height)
        else:
            tile_width, _, pixels = _decode(path.read_bytes())
        offset = ((row % size) * tile_width + column % size) * repeat * 4
        expected = pixels[offset : offset + 4]
        if expected[3] != 255:
            continue
        x, z = sample_position(manifest, column, row)
        page.evaluate("([x,z]) => window.TerrainMapViewer.navigate(x,z)", [x, z])
        page.evaluate(
            "s => window.TerrainMapViewer.setZoom(s)", state(page)["limits"]["maxZoom"]
        )
        page.wait_for_load_state("networkidle")
        canvas = page.locator("#tv-map-0")
        canvas.scroll_into_view_if_needed()
        box = canvas.bounding_box()
        clip = {
            "x": box["x"] + box["width"] / 2 + 20,
            "y": box["y"] + box["height"] / 2 + 20,
            "width": 1,
            "height": 1,
        }
        actual = None
        for _ in range(10):
            _, _, actual = _decode(page.screenshot(clip=clip))
            if actual == expected:
                break
            page.wait_for_timeout(50)
        require(
            actual == expected,
            f"High-zoom pixel at cell {column},{row}: expected {list(expected)}, observed {list(actual)}",
        )
        checked += 1
    return checked


def check_report(report, *, screenshot=None, browser_executable=None):
    from playwright.sync_api import sync_playwright

    report = report.resolve(strict=True)
    manifest = json.loads(ManifestParser(report.read_text(encoding="utf-8")).text)
    require(
        manifest.get("kind") == "preview-map-viewer",
        "Report has no map viewer manifest",
    )
    checks, remote, errors = [], [], []
    known = choose_cell(report.parent, manifest)
    started = time.monotonic()

    with sync_playwright() as playwright:
        launch = {"headless": True}
        if browser_executable:
            launch["executable_path"] = str(browser_executable.resolve(strict=True))
        browser = playwright.chromium.launch(**launch)
        context = browser.new_context(viewport={"width": 1440, "height": 960})
        page = context.new_page()
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on(
            "request",
            lambda request: remote.append(request.url)
            if urlparse(request.url).scheme in ("http", "https", "ws", "wss")
            else None,
        )
        page.goto(report.as_uri(), wait_until="load")
        page.wait_for_function("Boolean(window.TerrainMapViewer)")
        require(
            page.locator("#terrain-viewer").is_visible(),
            "Interactive viewer did not appear",
        )
        checks.append("direct-file-opening")

        viewer_text = page.locator("#terrain-viewer").inner_text()
        require(
            all(label in viewer_text for label in (" · Earth zoom", "N ↑", "−")),
            "Viewer labels lost their UTF-8 characters",
        )
        checks.append("utf8-viewer-labels")
        initial = state(page)
        if initial["scale"] < 1 and manifest["layers"][0].get("overviewPolicy"):
            round_level = (
                math.floor
                if manifest["layers"][0].get("levelPolicy") == "continuous-area"
                else math.ceil
            )
            expected = min(
                round_level(math.log2(1 / initial["scale"])),
                max(level["level"] for level in manifest["layers"][0]["levels"]),
            )
            page.wait_for_function(
                "level => window.TerrainMapViewer.getState().pyramidLevels?.[0]?.[0] >= level",
                arg=expected,
            )
            checks.append("minified-view-uses-aggregated-overview")

        if manifest.get("imageOnly"):
            checks.extend(check_image_navigation(page, manifest))
            checks.append(
                f"exact-high-zoom-edge-pixels:{check_edge_pixels(page, report, manifest)}"
            )
            current = state(page)
        elif known:
            column, row, terrain_y = known
            x, z = sample_position(manifest, column, row)
            page.locator("#tv-x").fill(str(x))
            page.locator("#tv-z").fill(str(z))
            page.locator("#tv-navigate").click()
            wait_for_cell(page, column, row)
            page.wait_for_function(
                "y => document.querySelector('[data-field=terrainY]').textContent.trim() === String(y)",
                arg=terrain_y,
            )
            before = state(page)
            require(
                before["sampledPosition"] == [x, z],
                "Selected coordinate differs from clamped sample centre",
            )
            if manifest.get("inspectBundle"):
                expected = [
                    "python",
                    "scripts/visualtest/cli.py",
                    "inspect",
                    manifest["inspectBundle"]["path"],
                    "--at",
                    str(x),
                    str(z),
                ]
                require(
                    page.evaluate("window.TerrainMapViewer.inspectArguments()")
                    == expected,
                    "Inspect arguments differ from the retained parent/sample",
                )
                page.evaluate(
                    "Object.defineProperty(navigator, 'clipboard', {configurable:true, value:{writeText: async text => {window.copiedInspect=text;}}})"
                )
                page.locator("#tv-copy-inspect").click()
                page.wait_for_function("typeof window.copiedInspect === 'string'")
                expected_command = "& " + " ".join(
                    "'" + value.replace("'", "''") + "'" for value in expected
                )
                require(
                    page.evaluate("window.copiedInspect") == expected_command,
                    "Copied PowerShell command does not preserve exact arguments",
                )
                checks.append("copy-offline-inspect-command")
                page.evaluate("window.copiedInspect = null")
                page.locator("#tv-copy-inspect-sh").click()
                page.wait_for_function("typeof window.copiedInspect === 'string'")
                expected_shell = " ".join(
                    "'" + value.replace("'", "'\"'\"'") + "'" for value in expected
                )
                require(
                    page.evaluate("window.copiedInspect") == expected_shell,
                    "Copied POSIX command does not preserve exact arguments",
                )
                checks.append("copy-posix-inspect-command")
            if manifest.get("zoom") is not None:
                span = 256 * 2 ** manifest["zoom"]
                if -span / 2 <= x < span / 2 and -span / 2 <= z < span / 2:
                    expected_geo = [
                        x / span * 360,
                        math.degrees(math.atan(math.sinh(-z / span * 2 * math.pi))),
                    ]
                    actual_geo = page.evaluate(
                        "([x,z]) => window.TerrainMapViewer.geographic(x,z)", [x, z]
                    )
                    require(
                        all(
                            abs(actual - expected) < 1e-9
                            for actual, expected in zip(actual_geo, expected_geo)
                        ),
                        "Browser geographic coordinate differs from projection",
                    )
            page.locator("#tv-copy").click()
            require(
                f"X {x} Z {z}" in page.locator("#tv-copy-text").input_value(),
                "Copy text omits the actual sampled coordinate",
            )
            checks.append("projection-and-coordinate-copy")
            for layer in manifest["layers"]:
                page.locator("#tv-layer-primary").select_option(layer["id"])
                after = state(page)
                for key in ("centre", "scale", "selected"):
                    require(
                        before[key] == after[key], f"Switching layers changed {key}"
                    )
            checks.append("known-numeric-sample-and-layer-persistence")

            page.locator("#tv-linked").check()
            require(state(page)["linked"], "Linked second pane did not enable")
            require(
                page.locator("#tv-map-1").is_visible(), "Linked pane has no visible map"
            )
            if len(manifest["layers"]) > 1:
                page.locator("#tv-layer-secondary").select_option(
                    manifest["layers"][0]["id"]
                )
            require(
                state(page)["selected"] == before["selected"],
                "Second pane reset pinned sample",
            )
            checks.append("linked-second-pane")

            # Exercise real focused keyboard controls, then confirm pin stability.
            map_canvas = page.locator("#tv-map-0")
            map_canvas.focus()
            page.keyboard.press("+")
            page.keyboard.press("ArrowRight")
            page.keyboard.press("-")
            page.keyboard.press("Home")
            require(
                page.evaluate("document.activeElement.id") == "tv-map-0",
                "Map keyboard focus was lost",
            )
            require(
                state(page)["selected"] == before["selected"],
                "Keyboard navigation lost pinned cell",
            )
            checks.append("map-keyboard-navigation")

            page.evaluate(
                "s => window.TerrainMapViewer.setZoom(s)", manifest["limits"]["maxZoom"]
            )
            page.evaluate("([x,z]) => window.TerrainMapViewer.navigate(x,z)", [x, z])
            require(
                map_canvas.evaluate(
                    "canvas => !canvas.getContext('2d').imageSmoothingEnabled"
                ),
                "High zoom smooths categorical pixels",
            )
            checks.append("nearest-neighbour-high-zoom")
            edge_pixels = check_edge_pixels(page, report, manifest)
            checks.append(f"exact-high-zoom-edge-pixels:{edge_pixels}")

            # Visit more chunks than the numeric cache can hold and revisit
            # them, keeping load concurrency and retained cache sizes bounded.
            records = manifest["dataTiles"]
            sampled = (
                records
                if len(records) <= 32
                else [records[i * (len(records) - 1) // 31] for i in range(32)]
            )
            for record in sampled * 2:
                col, row = record["window"][:2]
                page.evaluate(
                    "([c,r]) => window.TerrainMapViewer.pinCell(c,r)", [col, row]
                )
                wait_for_cell(page, col, row)
            current = state(page)
            require(
                current["dataCacheEntries"] <= manifest["limits"]["dataCacheEntries"],
                "Numeric cache grew beyond its bound",
            )
            require(
                current["imageCacheEntries"] <= manifest["limits"]["imageCacheEntries"],
                "Image cache grew beyond its bound",
            )
            require(
                current["activeDataScripts"] == 0 and current["queuedDataScripts"] == 0,
                "Completed navigation retained pending data scripts",
            )
            require(
                page.locator('script[src*="/data/"]').count() == 0,
                "Completed numeric script elements were retained",
            )
            checks.append("bounded-repeated-chunk-navigation")
            corners = (
                (0, 0),
                (manifest["grid"]["width"] - 1, manifest["grid"]["height"] - 1),
            )
            for column, row in corners:
                covered = any(
                    record["window"][0]
                    <= column
                    < record["window"][0] + record["window"][2]
                    and record["window"][1]
                    <= row
                    < record["window"][1] + record["window"][3]
                    for record in manifest["dataTiles"]
                )
                if covered:
                    continue
                x, z = sample_position(manifest, column, row)
                page.evaluate(
                    "([x,z]) => window.TerrainMapViewer.navigate(x,z)", [x, z]
                )
                wait_for_cell(page, column, row)
                require(
                    page.locator("#tv-sample-status")
                    .inner_text()
                    .startswith("Unobserved"),
                    "Pending coverage has no missing-data explanation",
                )
                require(
                    page.locator('[data-field="terrainY"]').inner_text()
                    == "Unobserved",
                    "Pending coverage fabricated terrain",
                )
                require(
                    page.locator("#tv-map-0").evaluate(
                        "canvas => getComputedStyle(canvas).backgroundImage.includes('gradient')"
                    ),
                    "Missing coverage has no distinct hatched background",
                )
                checks.append("missing-regional-coverage")
                current = state(page)
                break
        else:
            text = page.locator("#terrain-viewer").inner_text().lower()
            require(
                "unobserved" in text or "no" in text,
                "Empty report does not explain missing terrain",
            )
            current = state(page)
            checks.append("empty-region")

        checks.extend(check_raster_contract(page, report, manifest))
        checks.extend(check_sampled_contract(page, manifest))
        checks.extend(check_packed_failures(browser, report, manifest))
        page.set_viewport_size({"width": 390, "height": 844})
        page.wait_for_timeout(100)
        dimensions = page.locator("#terrain-viewer").evaluate(
            "element => ({width:element.clientWidth,scroll:element.scrollWidth})"
        )
        require(
            dimensions["scroll"] <= dimensions["width"] + 2,
            "Narrow viewer has horizontal overflow",
        )
        checks.append("narrow-layout")
        if screenshot:
            screenshot = screenshot.resolve()
            if screenshot.exists():
                raise FileExistsError(f"Screenshot must be new: {screenshot}")
            screenshot.parent.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(screenshot), full_page=True)

        plain = browser.new_context(
            java_script_enabled=False, viewport={"width": 1280, "height": 900}
        )
        fallback = plain.new_page()
        fallback.goto(report.as_uri(), wait_until="load")
        image_links = fallback.locator('a[href$=".png"]')
        if manifest["layers"]:
            require(image_links.count() > 0, "No-script native images are unavailable")
            for href in image_links.evaluate_all(
                "links => links.map(link => link.getAttribute('href'))"
            ):
                local_file(report.parent, href)
        checks.append("no-script-native-evidence")
        require(not remote, f"Viewer requested remote resources: {remote}")
        require(not errors, f"Viewer JavaScript errors: {errors}")
        checks.append("no-remote-requests-or-script-errors")
        version = browser.version
        browser.close()
    return {
        "schemaVersion": 1,
        "kind": "preview-map-viewer-browser-check",
        "status": "passed",
        "report": str(report),
        "browser": version,
        "atUtc": datetime.now(timezone.utc).isoformat(),
        "wallTimeSeconds": time.monotonic() - started,
        "checks": checks,
        "knownSample": known,
        "dataChunks": len(manifest["dataTiles"]),
        "remoteRequests": remote,
        "finalState": current,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--report", type=Path, help="Existing local report.html")
    source.add_argument(
        "--fixture-dir",
        type=Path,
        help="New directory for synthetic cache, clipped, partial and empty CI reports",
    )
    parser.add_argument("--output", type=Path, help="New JSON acceptance receipt")
    parser.add_argument(
        "--screenshot", type=Path, help="Optional new narrow-layout screenshot"
    )
    parser.add_argument(
        "--browser-executable",
        type=Path,
        help="Optional existing Chromium/Chrome executable",
    )
    args = parser.parse_args()
    if args.output and args.output.exists():
        parser.error("--output must be a new file")
    try:
        reports = (
            build_fixtures(args.fixture_dir) if args.fixture_dir else [args.report]
        )
        results = [
            check_report(
                report,
                screenshot=args.screenshot if number == 0 else None,
                browser_executable=args.browser_executable,
            )
            for number, report in enumerate(reports)
        ]
        result = (
            results[0]
            if args.report
            else {
                "schemaVersion": 1,
                "kind": "preview-map-viewer-browser-suite",
                "status": "passed",
                "synthetic": True,
                "reports": results,
            }
        )
    except Exception as error:
        print(f"Map viewer browser check failed: {error}", file=sys.stderr)
        return 1
    encoded = json.dumps(result, indent=2, allow_nan=False) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x", encoding="utf-8") as stream:
            stream.write(encoded)
    print(encoded, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
