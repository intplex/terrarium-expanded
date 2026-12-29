"""Synthetic block-level geography for browser zoom and cache acceptance."""

import json
import shutil
from array import array
from pathlib import Path

from visualtest.maps.raster_png import rgba_png
from visualtest.tests.browser_viewer_data import packed_script


def build_image_fixtures(directory):
    from visualtest.maps.region_image import export_images
    from visualtest.tests.test_preview_compare import BEFORE, PreviewCompareTests

    fixture = PreviewCompareTests()
    fixture.setUp()
    try:
        source = fixture.produce("scene", BEFORE)
        reports = []
        for folder, scale, spacing in (("magnified", 3, 1), ("clipped", 1, 2)):
            result = export_images(
                source,
                directory / folder,
                "topography,water",
                scale=scale,
                minimum_spacing=spacing,
            )
            reports.append(Path(result["report"]))
        return reports
    finally:
        fixture.doCleanups()


def _water(column, row):
    return (column - 112) ** 2 * 64**2 + (row - 304) ** 2 * 48**2 < (48 * 64) ** 2 or (
        328 <= column < 408 and 80 <= row < 144
    )


def _raster_levels(root, size, pixels, wet, selected):
    count = array("Q", (value for value in selected))
    colors = [
        array("Q", (value for value in pixels[channel::4])) for channel in range(3)
    ]
    water = array("Q", (value for value in wet))
    width = height = size
    inventories = {"topography": [], "water": []}
    level = 0
    while True:
        topography = bytearray(width * height * 4)
        categorical = bytearray(width * height * 4)
        for index, area in enumerate(count):
            if not area:
                continue
            color = bytes(
                (colors[channel][index] * 2 + area) // (area * 2)
                for channel in range(3)
            )
            topography[index * 4 : index * 4 + 4] = color + b"\xff"
            wet_color = (28, 112, 184) if water[index] * 2 > area else (160, 120, 72)
            categorical[index * 4 : index * 4 + 4] = bytes(wet_color) + b"\xff"
        for name, rgba in (("topography", topography), ("water", categorical)):
            if level == 0:
                (root / f"{name}.png").write_bytes(rgba_png(width, height, rgba))
            inventory = inventories[name]
            inventory.append(
                {
                    "level": level,
                    "width": width,
                    "height": height,
                    "tileSize": 32,
                    "template": f"viewer/{name}/{{level}}/{{column}}-{{row}}.png",
                }
            )
            present = []
            for row in range(0, height, 32):
                for column in range(0, width, 32):
                    tw, th = min(32, width - column), min(32, height - row)
                    tile = b"".join(
                        rgba[
                            ((row + z) * width + column) * 4 : (
                                (row + z) * width + column + tw
                            )
                            * 4
                        ]
                        for z in range(th)
                    )
                    if not any(tile[3::4]):
                        continue
                    path = (
                        root / f"viewer/{name}/{level}/{column // 32}-{row // 32}.png"
                    )
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(rgba_png(tw, th, tile))
                    present.append([column // 32, row // 32])
            if len(present) < ((width + 31) // 32) * ((height + 31) // 32):
                inventory[-1]["presentTiles"] = present
        if width == height == 1:
            return inventories
        next_width, next_height = (width + 1) // 2, (height + 1) // 2
        next_planes = [array("Q", [0]) * (next_width * next_height) for _ in range(5)]
        for row in range(height):
            for column in range(width):
                source = row * width + column
                destination = (row // 2) * next_width + column // 2
                for target, previous in zip(
                    next_planes, [count, water, *colors], strict=True
                ):
                    target[destination] += previous[source]
        count, water, *colors = next_planes
        width, height = next_width, next_height
        level += 1


def build_dense_zoom_fixture(root, *, sample_percent=100):
    """Keep dense block coordinates, partial water and >64 visible raster tiles."""
    if sample_percent not in (25, 100):
        raise ValueError("The synthetic viewer fixture defines only 25% and 100% masks")
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=False)
    size = 512
    selected = bytearray(
        sample_percent == 100
        or (column % 2 == 0 and row % 2 == 0 and (column >= 32 or row >= 32))
        for row in range(size)
        for column in range(size)
    )
    wet = bytearray(
        _water(column, row) for row in range(size) for column in range(size)
    )
    pixels = bytearray()
    for row in range(size):
        for column in range(size):
            color = (
                (28, 112, 184)
                if wet[row * size + column]
                else (96 + column // 4, 80 + row // 8, 72)
            )
            pixels.extend(
                (*color, 255) if selected[row * size + column] else (0, 0, 0, 0)
            )
    retained_wet = bytearray(
        value * mask for value, mask in zip(wet, selected, strict=True)
    )
    levels = _raster_levels(root, size, pixels, retained_wet, selected)
    coverage = {
        "plannedSamples": size * size,
        "completedSamples": size * size,
        "validSamples": sum(selected),
    }
    manifest = {
        "schemaVersion": 1,
        "kind": "preview-map-viewer",
        "id": "synthetic-dense-zoom"
        if sample_percent == 100
        else "synthetic-sampled-zoom",
        "title": "Synthetic dense block-grid lakes; not production geography",
        "zoom": 8,
        "samplePercent": sample_percent,
        "samplingSeed": "9007199254740993",
        "blockBounds": {
            "minX": -257,
            "minZ": -255,
            "maxXExclusive": 255,
            "maxZExclusive": 257,
        },
        "grid": {"width": size, "height": size, "blocksPerPixel": 1},
        "coverage": coverage,
        "observedSampleWindow": [0, 0, size, size],
        "limits": {
            "imageCacheEntries": 64,
            "dataCacheEntries": 8,
            "minZoom": 1 / size,
            "maxZoom": 64,
        },
        "layers": [],
        "dataTiles": [],
        "ownerTiles": [],
        "conventions": {
            "overview": "Synthetic actual-block coverage, continuous topography and strict-majority water."
        },
    }
    for name, window in (
        ("west", [0, 0, 257, size]),
        ("east", [257, 0, size - 257, size]),
    ):
        relative = f"owners/{name}.json"
        path = root / relative
        path.parent.mkdir(exist_ok=True)
        path.write_text(
            json.dumps({"kind": "synthetic-owner", "id": name}), encoding="utf-8"
        )
        manifest["ownerTiles"].append(
            {
                "id": name,
                "window": window,
                "evidence": [{"label": f"Synthetic {name} owner", "href": relative}],
                "sourceSummary": {"syntheticOwner": name},
            }
        )
    for name in ("topography", "water"):
        manifest["layers"].append(
            {
                "id": name,
                "title": name.title(),
                "image": f"{name}.png",
                "imageLabel": "Static overview PNG",
                "levels": levels[name],
                "levelPolicy": "continuous-area"
                if name == "topography"
                else "majority-water",
                "overviewPolicy": "synthetic-dense-blocks",
                "coverage": coverage,
                "legend": {
                    "title": name.title(),
                    "waterTypeSwatches": [
                        {"label": "Dry", "color": "#a07848"},
                        {"label": "Lake", "color": "#1c70b8"},
                    ],
                },
            }
        )
    for row in range(0, size, 128):
        for column in range(0, size, 128):
            identifier = f"data-{len(manifest['dataTiles']):06d}"
            kinds = [
                2 if wet[z * size + x] and selected[z * size + x] else 0
                for z in range(row, row + 128)
                for x in range(column, column + 128)
            ]
            validity = [
                selected[z * size + x]
                for z in range(row, row + 128)
                for x in range(column, column + 128)
            ]
            heights = [
                10 if value else 20 if observed else 0
                for value, observed in zip(kinds, validity, strict=True)
            ]
            fields = {
                name: {"values": values, "validity": validity}
                for name, values in (
                    ("terrainY", heights),
                    ("effectiveSolidTopY", heights),
                    ("mappedWaterType", kinds),
                )
            }
            window = [column, row, 128, 128]
            relative = f"viewer/data/{identifier}.js"
            path = root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                packed_script(
                    identifier, {"id": identifier, "window": window, "fields": fields}
                ),
                encoding="utf-8",
            )
            manifest["dataTiles"].append(
                {
                    "id": identifier,
                    "path": relative,
                    "window": window,
                    "ownerIds": [
                        owner["id"]
                        for owner in manifest["ownerTiles"]
                        if column < owner["window"][0] + owner["window"][2]
                        and column + 128 > owner["window"][0]
                    ],
                }
            )
    assets = Path(__file__).parents[1] / "assets"
    for name in ("map-viewer.css", "map-viewer-raster.js", "map-viewer.js"):
        shutil.copyfile(assets / name, root / "viewer" / name)
    (root / "viewer/manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    page = (
        '<!doctype html><html lang="en"><meta charset="utf-8"><title>Synthetic dense lakes</title>'
        "<style>body{max-width:1000px;margin:1rem auto;font:16px system-ui}</style>"
        '<link rel="stylesheet" href="viewer/map-viewer.css"><div id="terrain-viewer"></div>'
        '<p><a href="topography.png">Native topography PNG</a> · <a href="water.png">Native water PNG</a></p>'
        '<script id="terrain-viewer-manifest" type="application/json">'
        + json.dumps(manifest)
        + "</script>"
        '<script defer src="viewer/map-viewer-raster.js"></script><script defer src="viewer/map-viewer.js"></script>'
    )
    report = root / "report.html"
    report.write_text(page, encoding="utf-8")
    return report
