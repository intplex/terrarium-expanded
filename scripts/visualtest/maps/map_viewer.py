"""Bounded local map assets from verified previews; no producer or web service.

Numeric scripts are deliberately data-only calls, rather than fetch requests:
classic local scripts work when the report is opened directly with file://.
The browser loads one bounded chunk at a time and displays a tiled pyramid.
"""

from __future__ import annotations

import json
import os
import re
import struct
import zlib
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import quote

from visualtest.maps.continuous_raster import continuous_levels
from visualtest.maps.quality_policy import _coverage_category
from visualtest.maps.raster_png import rgba_png
from visualtest.maps.raster_pyramid import (
    OVERVIEW_NOTE,
    SEMANTIC_POLICY,
    UNKNOWN,
    raster_levels,
)
from visualtest.maps.relief import (
    FIELD_ATTRIBUTES,
    _plane,
    mapped_water_decision,
    tile_placement,
)
from visualtest.maps.water_policy import TYPE_COLORS
from visualtest.previews.bundle import (
    MAX_REGIONAL_SAMPLES,
    SPACINGS,
    digest,
    filesystem_path,
    read_json,
    regional_bounds,
)

DATA_EDGE = 128
IMAGE_EDGE = 256
MAX_SCRIPT_BYTES = 8 * 1024 * 1024
MAX_PNG_BYTES = MAX_REGIONAL_SAMPLES * 5 + 1024 * 1024
ASSETS = Path(__file__).parents[1] / "assets"


def script_json(value):
    """Encode JSON safely both as script content and in an inert HTML script."""
    return (
        json.dumps(value, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )


def _write(path, content):
    path = filesystem_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(content)


def _local(root, relative):
    """Only generated assets beneath this report can be loaded as scripts/images."""
    if (
        not isinstance(relative, str)
        or not relative
        or "\\" in relative
        or ":" in relative
        or Path(relative).is_absolute()
        or any(part in ("..", ".") for part in relative.split("/"))
    ):
        raise ValueError("Viewer assets require safe local relative paths")
    path = (root / relative).resolve(strict=True)
    if not path.is_relative_to(root.resolve()):
        raise ValueError("Viewer asset escaped the report directory")
    return path


def _href(output, path):
    path = Path(path).resolve(strict=True)
    try:
        return quote(os.path.relpath(path, output).replace(os.sep, "/"), safe="/.-_")
    except ValueError:
        return path.as_uri()


def _read_rgba(path, width, height):
    """Read the filter-zero RGBA format emitted by our offline renderers.

    This intentionally isn't a general image reader. Declared dimensions and
    the exact decoded length bound inflation; every chunk CRC is checked.
    """
    with filesystem_path(path).open("rb") as stream:
        data = stream.read(MAX_PNG_BYTES + 1)
    if len(data) > MAX_PNG_BYTES or data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("Viewer source must be a bounded renderer PNG")
    position, seen_header, ended = 8, False, False
    compressed = bytearray()
    while position < len(data):
        if position + 12 > len(data):
            raise ValueError("Truncated viewer PNG chunk")
        size = struct.unpack_from(">I", data, position)[0]
        kind = data[position + 4 : position + 8]
        if size > MAX_PNG_BYTES or position + size + 12 > len(data):
            raise ValueError("Viewer PNG chunk exceeds its byte bound")
        payload = data[position + 8 : position + 8 + size]
        checksum = struct.unpack_from(">I", data, position + 8 + size)[0]
        if zlib.crc32(kind + payload) & 0xFFFFFFFF != checksum:
            raise ValueError("Viewer PNG CRC mismatch")
        if not seen_header and kind != b"IHDR":
            raise ValueError("Viewer PNG requires an initial IHDR")
        position += size + 12
        if kind == b"IHDR":
            if seen_header or payload != struct.pack(
                ">IIBBBBB", width, height, 8, 6, 0, 0, 0
            ):
                raise ValueError(
                    "Viewer PNG does not match its verified grid / RGBA format"
                )
            seen_header = True
        elif kind == b"IDAT":
            compressed.extend(payload)
        elif kind == b"IEND":
            if payload or position != len(data):
                raise ValueError("Viewer PNG has trailing bytes")
            ended = True
            break
        else:
            raise ValueError("Unsupported chunk in renderer PNG")
    if not ended:
        raise ValueError("Viewer PNG has no complete IEND")
    expected = height * (width * 4 + 1)
    try:
        decoder = zlib.decompressobj()
        raw = decoder.decompress(compressed, expected + 1)
    except zlib.error as error:
        raise ValueError("Invalid viewer PNG compression") from error
    if (
        len(raw) != expected
        or not decoder.eof
        or decoder.unused_data
        or decoder.unconsumed_tail
    ):
        raise ValueError("Viewer PNG decoded length differs from grid")
    stride = width * 4
    pixels = bytearray(width * height * 4)
    for row in range(height):
        start = row * (stride + 1)
        if raw[start] != 0:
            raise ValueError("Viewer requires renderer filter-zero PNG rows")
        pixels[row * stride : (row + 1) * stride] = raw[start + 1 : start + 1 + stride]
    return pixels


def _overview_level(levels, minimum_scale: float = 1):
    return next(
        (
            level
            for level in levels
            if level["width"] <= IMAGE_EDGE
            and level["height"] <= IMAGE_EDGE
            and 2 ** level["level"] >= minimum_scale
        ),
        levels[-1],
    )


def _pyramid(
    output,
    prefix,
    image,
    width,
    height,
    directory,
    *,
    semantic_mask=None,
    column_widths=None,
    row_heights=None,
    sampled=False,
) -> list[dict[str, Any]]:
    pixels = _read_rgba(image, width, height)
    palette = (
        {
            0: TYPE_COLORS["dry"],
            1: TYPE_COLORS["ocean"],
            2: TYPE_COLORS["LAKE"],
            3: TYPE_COLORS["RIVER"],
        }
        if prefix == "water"
        else None
    )
    levels = []
    rasters = (
        continuous_levels(
            pixels,
            width,
            height,
            max_edge=1,
            column_widths=column_widths,
            row_heights=row_heights,
            sampled=sampled,
        )
        if prefix == "topography"
        else raster_levels(
            pixels,
            width,
            height,
            max_edge=1,
            semantic_mask=semantic_mask,
            column_widths=column_widths,
            row_heights=row_heights,
            palette=palette,
            sampled=sampled,
        )
    )
    for level, raster in enumerate(rasters):
        width, height, pixels = raster.width, raster.height, raster.pixels
        template = f"{directory}/{prefix}/level-{{level}}/{{column}}-{{row}}.png"
        columns, rows = (
            (width + IMAGE_EDGE - 1) // IMAGE_EDGE,
            (height + IMAGE_EDGE - 1) // IMAGE_EDGE,
        )
        levels.append(
            dict(
                level=level,
                width=width,
                height=height,
                tileSize=IMAGE_EDGE,
                columns=columns,
                rows=rows,
                template=template,
            )
        )
        for row in range(rows):
            y, th = row * IMAGE_EDGE, min(IMAGE_EDGE, height - row * IMAGE_EDGE)
            for column in range(columns):
                x, tw = (
                    column * IMAGE_EDGE,
                    min(IMAGE_EDGE, width - column * IMAGE_EDGE),
                )
                tile = b"".join(
                    pixels[((y + v) * width + x) * 4 : ((y + v) * width + x + tw) * 4]
                    for v in range(th)
                )
                _write(
                    output / template.format(level=level, column=column, row=row),
                    rgba_png(tw, th, tile),
                )
    return levels


def _record_semantics(mask, fields, column, row, width, height, raster_width):
    field = fields.get("mappedWaterType")
    if field is None:
        return
    codes = {"dry": 0, "ocean": 1, "lake": 2, "river": 3, "ocean+inland": 1}
    for y in range(height):
        for x in range(width):
            source = y * width + x
            if field["validity"][source] == 1:
                label = field["dictionary"][field["values"][source]]
                mask[(row + y) * raster_width + column + x] = codes.get(label, UNKNOWN)


def _fields(tile):
    count = tile.receipt["grid"]["width"] * tile.receipt["grid"]["height"]
    fields, observed = {}, {}
    for name, plane in tile.planes.items():
        if (
            plane.metadata.get("role") == "validity"
            or name == "columnValid"
            or name.endswith("Valid")
        ):
            continue
        values, codes = _plane(tile, name, count)
        observed[name] = values
        fields[name] = {
            "values": [value if value is not None else 0 for value in values],
            "validity": codes,
        }
        for key in ("dictionary", "codes", "units"):
            if key in plane.metadata:
                fields[name][key] = plane.metadata[key]
    # Historical optional fields stay explicitly unobserved.
    for name in FIELD_ATTRIBUTES:
        observed.setdefault(name, [None] * count)
    raster = SimpleNamespace(
        **{attribute: observed[name] for name, attribute in FIELD_ATTRIBUTES.items()}
    )
    columns = list(tile.planes["columnValid"].iter_values())
    quality_dictionary = ["valid", "degraded", "unavailable", "outside-coverage"]
    support = [_coverage_category(raster, i, columns[i])[0] for i in range(count)]
    fields["sourceSupport"] = dict(
        values=[quality_dictionary.index(value) for value in support],
        validity=[1] * count,
        dictionary=quality_dictionary,
    )
    if tile.settings is None:
        return fields
    settings = tile.settings
    heads, depths, kinds, head_codes, kind_codes, statuses = [], [], [], [], [], []
    status_dictionary = [
        "unobserved",
        "dry",
        "missing-candidate",
        "inconsistent-candidate",
        "out-of-build-range",
        "ineligible-band",
        "eligible",
    ]
    kind_dictionary = ["dry", "ocean", "lake", "river", "ocean+inland"]
    for i in range(count):
        bed, ocean = raster.heights[i], raster.ocean_mask[i]
        decision = mapped_water_decision(
            bed,
            ocean,
            raster.inland_water_interior[i],
            raster.water_body_kind[i],
            raster.inland_water_heights[i],
            raster.mapped_water_heights[i],
            settings["sea_level"],
            settings["min_y"],
            settings["min_y"] + settings["height"],
            inland_enabled=raster.inland_water_enabled[i],
        )
        head = decision.eligible_surface
        statuses.append(status_dictionary.index(decision.status))
        heads.append(head if head is not None else 0)
        depths.append(head - bed if head is not None else 0)
        observed_water = bed is not None and ocean is not None
        unresolved = decision.status in (
            "unobserved",
            "missing-candidate",
            "inconsistent-candidate",
        )
        head_codes.append(1 if head is not None else 0 if unresolved else 2)
        kind = "dry"
        if head is not None:
            has_ocean = decision.eligible_ocean_surface == head
            has_inland = decision.eligible_inland_surface == head
            kind = (
                "ocean"
                if has_ocean
                else "lake"
                if has_inland and raster.water_body_kind[i] == 1
                else "river"
            )
        kinds.append(kind_dictionary.index(kind))
        kind_codes.append(1 if observed_water and not unresolved else 0)
    fields["displayedWaterSurfaceY"] = dict(
        values=heads, validity=head_codes, units="block-y"
    )
    fields["mappedDepth"] = dict(values=depths, validity=head_codes, units="blocks")
    fields["mappedWaterType"] = dict(
        values=kinds, validity=kind_codes, dictionary=kind_dictionary
    )
    fields["mappedWaterStatus"] = dict(
        values=statuses, validity=[1] * count, dictionary=status_dictionary
    )
    return fields


def _evidence(tile, output, evidence_root):
    links = []
    if not tile.planes:
        return links
    # Every verified plane is stored beside the receipt, even in regional attempts.
    receipt_path = next(iter(tile.planes.values())).path.parent / "tile.json"
    if filesystem_path(receipt_path).is_file():
        links.append(
            dict(
                label="Verified numeric tile receipt", href=_href(output, receipt_path)
            )
        )
    if tile.quality and evidence_root:
        reference = tile.receipt.get("sourceQuality", {})
        # Quality references are rooted at the immutable worker attempt. Find it
        # using the verified plane/receipt, never by an unrestricted browser read.
        current = receipt_path.parent
        root = Path(evidence_root).resolve()
        while current.is_relative_to(root):
            if filesystem_path(current / "worker-result.json").is_file():
                for label, ref in [
                    ("Source quality evidence (batch scope)", reference),
                    *[
                        (f"{phase.capitalize()} consumed inputs (batch scope)", ref)
                        for phase, ref in tile.quality.get("inventory", {}).items()
                    ],
                ]:
                    if isinstance(ref.get("path"), str):
                        candidate = (current / ref["path"]).resolve()
                        if (
                            candidate.is_relative_to(root)
                            and filesystem_path(candidate).is_file()
                        ):
                            links.append(
                                dict(label=label, href=_href(output, candidate))
                            )
                break
            if current == root:
                break
            current = current.parent
    return links


def write_viewer(
    output,
    identifier,
    tiles,
    layers,
    *,
    bounds,
    grid,
    coverage=None,
    window=None,
    title=None,
    evidence_root=None,
    asset_directory="viewer",
    overview_minimum_spacing=1,
):
    """Publish immutable local assets from already verified tile/settings objects."""
    output = Path(output)
    if not re.fullmatch(r"(?:renders/render-[0-9a-f]{32}/)?viewer", asset_directory):
        raise ValueError("Unsafe viewer asset directory")
    bounds = regional_bounds(bounds)
    width, height, spacing = grid["width"], grid["height"], grid["blocksPerPixel"]
    if (
        any(type(value) is not int or value < 1 for value in (width, height, spacing))
        or width * height > MAX_REGIONAL_SAMPLES
        or spacing not in SPACINGS
    ):
        raise ValueError("Viewer grid exceeds the retained sample budget")
    if (
        width != (bounds["maxXExclusive"] - bounds["minX"] + spacing - 1) // spacing
        or height != (bounds["maxZExclusive"] - bounds["minZ"] + spacing - 1) // spacing
    ):
        raise ValueError("Viewer grid differs from bounds")
    tiles = list(tiles)
    zooms = {tile.settings.get("zoom") for tile in tiles if tile.settings}
    if len(zooms) > 1:
        raise ValueError("Viewer cannot synchronize incompatible Earth projections")
    zoom = next(iter(zooms), None)
    percent = (
        tiles[0].receipt.get("statistics", {}).get("samplePercent", 100)
        if tiles
        else 100
    )
    manifest: dict[str, Any] = dict(
        schemaVersion=1,
        kind="preview-map-viewer",
        id=identifier,
        title=title or identifier,
        blockBounds=bounds,
        grid=grid,
        observedSampleWindow=window,
        zoom=zoom,
        samplePercent=percent,
        coverage=coverage
        or dict(
            plannedSamples=width * height,
            completedSamples=sum(
                t.receipt["statistics"]["plannedSamples"] for t in tiles
            ),
            validSamples=sum(t.receipt["statistics"]["validSamples"] for t in tiles),
        ),
        layers=[],
        dataTiles=[],
        limits=dict(
            dataCacheEntries=8,
            imageCacheEntries=64,
            maxZoom=64,
            minZoom=1 / max(width, height),
        ),
        conventions=dict(
            samples="clamped-cell-centre-v1; gaps at spacing > 1 are unsampled",
            water="Mapped production model; no measured blocks",
            sources="Conservative batch inventory; not exact per-coordinate attribution",
            comparison="Linked panes share this verified grid and numeric palettes; use compare for independently retained previews",
            query="Offline inspect queries use the actual retained sample coordinate; commands are suggestions only",
        ),
    )
    if evidence_root is not None:
        query_root = Path(evidence_root).resolve()
        query_plan = query_root / "plan.json"
        if filesystem_path(query_plan).is_file() and read_json(query_plan).get(
            "kind"
        ) in ("preview-plan", "preview-regional-plan"):
            manifest["inspectBundle"] = {"path": str(query_root)}
    semantic_mask = (
        bytearray([UNKNOWN]) * (width * height)
        if any(name in ("topography", "water") for name in layers)
        else None
    )
    column_widths = [
        min(spacing, bounds["maxXExclusive"] - bounds["minX"] - x * spacing)
        for x in range(width)
    ]
    row_heights = [
        min(spacing, bounds["maxZExclusive"] - bounds["minZ"] - y * spacing)
        for y in range(height)
    ]
    occupied = bytearray(width * height)
    for tile in tiles:
        column, row = tile_placement(tile, bounds, spacing)
        tw, th = tile.receipt["grid"]["width"], tile.receipt["grid"]["height"]
        for v in range(th):
            start = (row + v) * width + column
            if any(occupied[start : start + tw]):
                raise ValueError("Viewer tiles overlap on the retained grid")
            occupied[start : start + tw] = b"\1" * tw
        fields = _fields(tile)
        if semantic_mask is not None:
            _record_semantics(semantic_mask, fields, column, row, tw, th, width)
        evidence = _evidence(tile, output, evidence_root)
        inventory = (
            (tile.quality or {}).get("generationInventory", {}).get("inventory", {})
        )
        summary = {
            key: inventory.get(key)
            for key in (
                "scope",
                "recordCount",
                "missingKeys",
                "changedKeys",
                "stableBatchIdentity",
            )
        }
        summary["provenanceStatus"] = (
            (tile.quality or {}).get("provenance", {}).get("status", "not-requested")
        )
        for y in range(0, th, DATA_EDGE):
            for x in range(0, tw, DATA_EDGE):
                cw, ch = min(DATA_EDGE, tw - x), min(DATA_EDGE, th - y)
                indexes = [
                    v * tw + u for v in range(y, y + ch) for u in range(x, x + cw)
                ]
                chunk_fields = {
                    key: {
                        **{
                            k: v
                            for k, v in field.items()
                            if k not in ("values", "validity")
                        },
                        "values": [field["values"][i] for i in indexes],
                        "validity": [field["validity"][i] for i in indexes],
                    }
                    for key, field in fields.items()
                }
                chunk_id = f"data-{len(manifest['dataTiles']):06d}"
                chunk_window = [column + x, row + y, cw, ch]
                payload = dict(id=chunk_id, window=chunk_window, fields=chunk_fields)
                content = f"TerrainViewerData({script_json(chunk_id)},{script_json(payload)});\n".encode(
                    "utf-8"
                )
                if len(content) > MAX_SCRIPT_BYTES:
                    raise ValueError("Viewer numeric chunk exceeds its byte budget")
                relative = f"{asset_directory}/data/{chunk_id}.js"
                _write(output / relative, content)
                manifest["dataTiles"].append(
                    dict(
                        id=chunk_id,
                        path=relative,
                        window=chunk_window,
                        evidence=evidence,
                        sourceSummary=summary,
                    )
                )
    for name, layer in layers.items():
        if not re.fullmatch(r"[a-z][a-z0-9-]{0,63}", name):
            raise ValueError("Unsafe viewer layer identifier")
        image = _local(output, layer["image"])
        item: dict[str, Any] = dict(
            id=name,
            title=layer["legend"].get("title", name),
            legend=layer["legend"],
            coverage=layer["coverage"],
            image=quote(layer["image"], safe="/.-_"),
            levels=_pyramid(
                output,
                name,
                image,
                width,
                height,
                asset_directory,
                semantic_mask=semantic_mask
                if name in ("topography", "water")
                else None,
                column_widths=column_widths,
                row_heights=row_heights,
                sampled=percent < 100,
            ),
        )
        overview = _overview_level(item["levels"], overview_minimum_spacing / spacing)
        layer["overview"] = overview["template"].format(
            level=overview["level"], column=0, row=0
        )
        if name == "topography":
            item["levelPolicy"] = layer["levelPolicy"] = "continuous-area"
            layer["nativeBlocksPerPixel"] = spacing
            manifest["conventions"]["overview"] = (
                "Topography averages the same stored surface colors at every zoom. Native coarse inputs still leave unobserved columns."
            )
        elif name == "water":
            item["overviewPolicy"] = layer["overviewPolicy"] = SEMANTIC_POLICY
            manifest["conventions"]["overview"] = OVERVIEW_NOTE
        metadata = layer["legend"].get("data")
        if metadata:
            relative = (Path(layer["image"]).parent / metadata).as_posix()
            _local(output, relative)
            item["metadata"] = quote(relative, safe="/.-_")
        overlay = layer["legend"].get("uncertaintyOverlay")
        if overlay:
            relative = (Path(layer["image"]).parent / overlay["image"]).as_posix()
            item["uncertaintyLevels"] = _pyramid(
                output,
                name + "-uncertainty",
                _local(output, relative),
                width,
                height,
                asset_directory,
            )
            last = _overview_level(
                item["uncertaintyLevels"], overview_minimum_spacing / spacing
            )
            layer["overviewOverlay"] = last["template"].format(
                level=last["level"], column=0, row=0
            )
        manifest["layers"].append(item)
    for asset in ("map-viewer-raster.js", "map-viewer.js", "map-viewer.css"):
        _write(output / asset_directory / asset, (ASSETS / asset).read_bytes())
    path = output / asset_directory / "manifest.json"
    _write(path, (script_json(manifest) + "\n").encode("utf-8"))
    return dict(path=f"{asset_directory}/manifest.json", sha256=digest(path))


def viewer_markup(output, reference):
    """Embed only escaped JSON; logic and numeric chunks remain local assets."""
    from visualtest.previews.bundle import read_json, verify_reference

    manifest = read_json(
        verify_reference(Path(output), reference), max_bytes=32 * 1024 * 1024
    )
    directory = Path(reference["path"]).parent.as_posix()
    return (
        f'<link rel="stylesheet" href="{directory}/map-viewer.css">'
        '<div id="terrain-viewer"></div>'
        "<noscript><p>JavaScript is disabled. Native maps, legends and numeric evidence are linked below.</p></noscript>"
        f'<p><a href="{directory}/manifest.json">Viewer grid, legends and local data index</a></p>'
        '<script id="terrain-viewer-manifest" type="application/json">'
        + script_json(manifest)
        + f'</script><script defer src="{directory}/map-viewer-raster.js"></script>'
        + f'<script defer src="{directory}/map-viewer.js"></script>'
    )
