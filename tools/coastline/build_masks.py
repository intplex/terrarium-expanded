"""Build the regional OSM land/sea masks. See tools/coastline/README.md."""

import argparse
import gzip
import hashlib
import json
import multiprocessing
import shutil
import struct
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zipfile import ZipFile

import numpy as np
import pyogrio
from pyproj import Transformer
from rasterio.features import rasterize
from rasterio.transform import Affine, from_bounds
from shapely import STRtree, box
from shapely.geometry import shape
from shapely.ops import transform

TERRAIN = (
    Path(__file__).resolve().parents[2]
    / "common/src/main/resources/data/terrarium_expanded/terrain"
)
SOURCE = "https://osmdata.openstreetmap.de/download/land-polygons-split-3857.zip"
BUILD = Path(__file__).resolve().parents[2] / "build/coastline"
HALF_WORLD = 20037508.342789244
STEP = 2 * HALF_WORLD / 64  # One z6 region contains 16384 by 16384 z12 samples.
SIZE = 16384


def download(path, refresh=False):
    if path.exists() and not refresh:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    modified = path.with_suffix(".last-modified")
    headers = {"User-Agent": "TerrariumExpanded-CoastlineBuilder/1.0"}
    if path.exists() and modified.is_file():
        headers["If-Modified-Since"] = modified.read_text().strip()
    print("Checking", SOURCE, flush=True)
    with TemporaryDirectory(dir=path.parent) as scratch:
        temp = Path(scratch) / path.name
        try:
            with urlopen(Request(SOURCE, headers=headers), timeout=120) as response:
                with temp.open("wb") as out:
                    shutil.copyfileobj(response, out, length=1024 * 1024)
                stamp = response.headers.get("Last-Modified", "")
        except HTTPError as error:
            if error.code == 304 and path.exists():
                return
            raise
        with ZipFile(temp) as archive:
            if (
                not any(
                    name.endswith("/land_polygons.shp") for name in archive.namelist()
                )
                or archive.testzip()
            ):
                raise ValueError("Invalid OSM land polygon archive")
        temp.replace(path)
        modified.write_text(stamp)


def world_regions():
    for x in range(64):
        for y in range(64):
            left, top = x * STEP - HALF_WORLD, HALF_WORLD - y * STEP
            yield (x, y), box(left, top - STEP, left + STEP, top)


def regions(registry):
    if registry is None:
        yield from world_regions()
        return
    project = Transformer.from_crs(4326, 3857, always_xy=True).transform
    for feature in json.loads(registry.read_text(encoding="utf-8"))["features"]:
        if feature["properties"].get("resolver") != "osm_coastline":
            continue
        area = transform(project, shape(feature["geometry"]))
        if area.is_empty or not area.is_valid:
            raise ValueError("Invalid region in registry")
        for key, cell in world_regions():
            if cell.intersects(area) and not cell.touches(area):
                yield key, cell


def encode(geometries, bounds, x, y):
    # Each z6 pixel represents a 64 by 64 patch. Only mixed patches need a bitmap.
    header = struct.pack(">4sBB", b"TXC1", x, y)
    if len(geometries) == 0:
        return header + bytes(65536)
    # EarthGenConfig.blockToGeo and depth interpolation use integer global pixels.
    # Move raster cell centers onto those points, including the first row and column.
    grid = from_bounds(*bounds, SIZE, SIZE) * Affine.translation(-0.5, -0.5)
    land = rasterize(
        geometries,
        out_shape=(SIZE, SIZE),
        dtype="uint8",
        transform=grid,
        skip_invalid=False,
    )
    packed = np.packbits(land, axis=1, bitorder="big")
    blocks = packed.reshape(256, 64, 256, 8).transpose(0, 2, 1, 3).reshape(65536, 512)
    flags = np.where(
        blocks.max(1) == 0, 0, np.where(blocks.min(1) == 255, 1, 2)
    ).astype("uint8")
    return header + flags.tobytes() + blocks[flags == 2].tobytes()


def encode_region(task):
    (x, y), bounds, geometries = task
    data = encode(geometries, bounds, x, y)
    return f"6/{x}/{y}.bin.gz", gzip.compress(data, compresslevel=9, mtime=0)


def build_regions(index, cells, workers):
    # Only the parent holds the global spatial index. Each worker receives one square.
    jobs = (
        (
            key,
            cell.bounds,
            index.geometries.take(index.query(cell, predicate="intersects")),
        )
        for key, cell in sorted(cells.items())
    )
    if workers == 1:
        yield from map(encode_region, jobs)
    else:
        with multiprocessing.get_context("spawn").Pool(workers) as pool:
            yield from pool.imap(encode_region, jobs, chunksize=1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--archive",
        type=Path,
        default=BUILD / SOURCE.split("/")[-1],
        help="Source ZIP. Downloaded automatically if missing",
    )
    parser.add_argument(
        "--refresh", action="store_true", help="Check upstream for a newer archive"
    )
    parser.add_argument("--output", type=Path, help="New directory to publish")
    coverage = parser.add_mutually_exclusive_group()
    coverage.add_argument(
        "--registry", type=Path, default=TERRAIN / "bad_tile_recovery.geojson"
    )
    coverage.add_argument(
        "--world",
        dest="registry",
        action="store_const",
        const=None,
        help="Build every Web Mercator region independently of the active recovery rules",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=1,
        help="Parallel rasterizers (allow about 1 GiB each)",
    )
    args = parser.parse_args()
    if args.workers < 1:
        parser.error("--workers must be positive")
    if args.output is None:
        args.output = BUILD / ("world" if args.registry is None else "regional") / "v1"
    cells = dict(regions(args.registry))
    if not cells:
        raise ValueError("No osm_coastline regions configured")
    if args.output.exists() and any(args.output.iterdir()):
        parser.error(
            "Choose a new --output for each release. Existing output will not be overwritten."
        )
    download(args.archive, args.refresh)
    with ZipFile(args.archive) as archive:
        shp = next(f for f in archive.namelist() if f.endswith("/land_polygons.shp"))
        credits = archive.read(shp.rsplit("/", 1)[0] + "/README.txt")
    with args.archive.open("rb") as file:
        source_hash = hashlib.file_digest(file, "sha256").hexdigest()
        print("Source SHA-256", source_hash)
    bounds = np.array([p.bounds for p in cells.values()])
    bbox = (*bounds.min(0)[:2], *bounds.max(0)[2:])
    frame = pyogrio.read_dataframe(
        f"/vsizip/{args.archive.resolve().as_posix()}/{shp}", columns=[], bbox=bbox
    )
    if frame.crs.to_epsg() != 3857 or frame.empty or not frame.geometry.is_valid.all():
        raise ValueError("Expected valid full-resolution EPSG:3857 land polygons")
    index = STRtree(frame.geometry)
    args.output.mkdir(parents=True, exist_ok=True)
    entries = {}
    for key, payload in build_regions(index, cells, args.workers):
        out = args.output / key
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(payload)
        entries[key] = {
            "bytes": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(),
        }
        print(f"{len(entries)}/{len(cells)}  {key}  {len(payload):,} bytes", flush=True)
    sizes = [entry["bytes"] for entry in entries.values()]
    (args.output / "SOURCE.txt").write_bytes(credits)
    shutil.copyfile(TERRAIN / "coastline/NOTICE.txt", args.output / "NOTICE.txt")
    manifest = {
        "format": "TXC1",
        "regionZoom": 6,
        "sampleZoom": 12,
        "source": SOURCE,
        "archiveSha256": source_hash,
        "bytes": sum(sizes),
        "tiles": entries,
    }
    if args.registry is None:
        manifest["coverage"] = "world"
    else:
        manifest["registrySha256"] = hashlib.sha256(
            args.registry.read_bytes()
        ).hexdigest()
    (args.output / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    print(
        f"{sum(sizes):,} bytes, median {np.median(sizes):,.0f}, maximum {max(sizes):,}"
    )


if __name__ == "__main__":
    main()
