"""Publish bounded image tiles and a small static overview from exact block sums."""

import math

import numpy as np

from visualtest.maps.map_viewer import _read_rgba
from visualtest.maps.raster_png import rgba_png

from .files import write_bytes
from .policy import IMAGE_EDGE
from .pyramid import dimensions, maximum_level, tile_rgba


def image_path(kind, level, column, row):
    return f"tiled/images/{kind}/level-{level}/{column}-{row}.png"


def record_asset(store, path, size):
    store.db.execute("INSERT OR REPLACE INTO assets VALUES(?,?)", (path, size))


def publish_images(store, output, width, height, sampled):
    for kind, level, column, row, shape in store.array_keys(dirty=True):
        values = store.array(kind, level, column, row, shape)
        pixels = tile_rgba(kind, level, column, row, values, width, height, sampled)
        path = image_path(kind, level, column, row)
        content = rgba_png(shape[1], shape[0], pixels.tobytes())
        write_bytes(output / path, content)
        record_asset(store, path, len(content))
        store.clean_array(kind, level, column, row)
    store.db.commit()


def layer_assets(store, output, plan, name, legend, coverage):
    width, height = plan["grid"]["width"], plan["grid"]["height"]
    levels = []
    all_keys = store.db.execute(
        "SELECT level,x,y FROM arrays WHERE kind=? ORDER BY level,y,x", (name,)
    ).fetchall()
    by_level = {}
    for level, x, y in all_keys:
        by_level.setdefault(level, []).append([x, y])
    for level in range(maximum_level(width, height) + 1):
        lw, lh = dimensions(width, height, level)
        item = dict(
            level=level,
            width=lw,
            height=lh,
            tileSize=IMAGE_EDGE,
            template=f"tiled/images/{name}/level-{{level}}/{{column}}-{{row}}.png",
        )
        present = by_level.get(level, [])
        if len(present) != math.ceil(lw / IMAGE_EDGE) * math.ceil(lh / IMAGE_EDGE):
            item["presentTiles"] = present
        levels.append(item)
    minimum = plan.get("overviewGrid", plan["grid"])["blocksPerPixel"]
    selected = min(maximum_level(width, height), math.ceil(math.log2(max(1, minimum))))
    ow, oh = dimensions(width, height, selected)
    if ow * oh > 1048576:
        raise ValueError("Static overview exceeds its bounded pixel budget")
    pixels = np.zeros((oh, ow, 4), dtype=np.uint8)
    for column, row in by_level.get(selected, []):
        tw, th = (
            min(IMAGE_EDGE, ow - column * IMAGE_EDGE),
            min(IMAGE_EDGE, oh - row * IMAGE_EDGE),
        )
        raw = _read_rgba(output / image_path(name, selected, column, row), tw, th)
        pixels[
            row * IMAGE_EDGE : row * IMAGE_EDGE + th,
            column * IMAGE_EDGE : column * IMAGE_EDGE + tw,
        ] = np.frombuffer(raw, dtype=np.uint8).reshape(th, tw, 4)
    path = f"tiled/overview/{name}.png"
    content = rgba_png(ow, oh, pixels.tobytes())
    write_bytes(output / path, content)
    record_asset(store, path, len(content))
    return dict(
        image=path,
        overview=path,
        imageLabel="Static overview PNG",
        legend=legend,
        coverage=coverage,
        levels=levels,
        levelPolicy="majority-water"
        if name in ("water", "coastline")
        else "continuous-area",
    )
