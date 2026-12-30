# OSM coastline masks

The `osm_coastline` resolver downloads one regional land mask at a time from a configured HTTP(S) origin. The JAR contains the rule, the decoder and the attribution. AWS Terrarium supplies elevation. The default dataset covers the entire Web Mercator grid. The [bundled polygon](../../common/src/main/resources/data/terrarium_expanded/terrain/bad_tile_recovery.geojson) covers the Canadian Arctic, Nares Strait and Greenland. Regional mirrors built for the former 45°W cutoff must include the additional regions east and south of that footprint. The mask determines the actual coastline within the polygon.

The source is the [full-resolution split Web Mercator land polygons](https://osmdata.openstreetmap.de/data/land-polygons.html) assembled from OpenStreetMap coastlines. Ocean is the complement of these polygons. Rivers and lakes remain the responsibility of the inland-water system.

## Data and distribution

[© OpenStreetMap contributors](https://www.openstreetmap.org/copyright). The derived regional database is distributed under [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/). Keep the [data notice](../../common/src/main/resources/data/terrarium_expanded/terrain/coastline/NOTICE.txt) with the masks. The code is licensed separately.

The 2026-12-15 07:00 UTC source archive used here was 957,523,940 bytes. Its SHA-256 was `1245a5a777696a6f2a1cb4e5aa292cf4417e3403a0407e91c5d18d208b2c95f3`. The upstream URL is updated in place. A different snapshot can change coastlines and counts.

| Original 130-region Arctic release | Compressed size |
| --- | ---: |
| All 130 files | 6,940,925 bytes (6.62 MiB) |
| Median file | 39,960 bytes |
| Largest file | 333,449 bytes |
| Region 6/19/5 at 81.344258, −67.729529 | 22,219 bytes |
| Region 6/16/5 at 81.490, −89.044 | 46,774 bytes |

The [worldwide v1 dataset](https://d127t6piqu53ls.cloudfront.net/osm-coastlines/v1/manifest.json) contains all 4,096 Web Mercator regions. Its masks total 49,924,027 bytes (47.61 MiB) compressed or 863,894,016 bytes (823.87 MiB) uncompressed. Only 1,121 squares need mixed land/sea patches. The others compress to small files containing just the header and patch flags.

The table describes the original, smaller Arctic footprint. The expanded rule uses the same worldwide v1 masks; regional mirrors must include every region intersecting the current rule. Regional builds and worldwide builds use the same format and file paths. Choose and test the depth source separately for each rule.

## Build the tiles

The normal Gradle build requires no geospatial tools. To build the dataset, use
Python 3.11+ in the repository `.venv` from [data builder setup](../README.md),
then run these commands from the repository root.

```powershell
python -m pip install -r tools/requirements-geospatial.txt
python tools/coastline/build_masks.py --world --workers 4
```

This downloads the source ZIP into `build/coastline/` if absent and writes `build/coastline/world/v1/6/X/Y.bin.gz`. No map service API key is required. The spatial index is shared by the dispatcher. Allow about 1 GiB of additional RAM per worker. The default is one worker.

Omit `--world` to build only the regions intersecting registered OSM polygons (default output `build/coastline/regional/v1/`). Use `--registry PATH` for a different registry or `--archive PATH` for an existing ZIP. The builder writes `manifest.json` last. It records the source hash, per-file SHA-256 hashes, compressed sizes and either world coverage or the registry hash. Keep the original archive separately to reproduce a release. Gradle `clean` removes build outputs.

To compare a newer source with the published data, build it in a separate directory.

```powershell
python tools/coastline/build_masks.py --world --workers 4 --refresh --output build/coastline/preview
```

The downloader uses a saved Last-Modified value for conditional refreshes per the [download policy](https://osmdata.openstreetmap.de/info/downloading.html). The builder refuses to overwrite nonempty directories. If a build stops early, restart in a new empty directory. Review the manifest before publication.

## Use the published masks

The mod defaults to the [worldwide dataset](https://d127t6piqu53ls.cloudfront.net/osm-coastlines/v1/manifest.json) on the ecoregion distribution. Set **Advanced → Source URLs → OSM Coastline Base URL** when creating an Earth world, or edit `coastline_base_url` in the server preset. Use the HTTP(S) directory immediately above `6/`. The world saves the chosen URL. Older worlds with no field inherit the default.

```json
{
  "coastline_base_url": "https://d127t6piqu53ls.cloudfront.net/osm-coastlines/v1"
}
```

For an installation-wide override, set `tiles.coastline.base_url` in `<gameDir>/config/terrarium-expanded.properties` or `TERRARIUM_COASTLINE_BASE_URL` in the launching process. The properties entry wins. An explicit blank override (`tiles.coastline.base_url=`) selects ordinary bathymetry. For a local check, run `python -m http.server 8765 --bind 127.0.0.1 --directory build/coastline/world/v1` and use `http://127.0.0.1:8765` as the base URL. Restart the game or server after changing an override.

Each world zoom uses the same files. One zoom 12 grid provides all supported sample locations, and zoom 6 determines the network request boundaries. The resolver's `settings.source_zoom` independently selects the ocean-depth grid. Confirmed land with nonpositive primary elevation tries finer Terrarium grids through zoom 12; positive primary land elevations need no recovery requests. Neither choice changes the masks. When using a regional mirror, check its coverage before activating additional polygons.

The first lookup in a region loads `6/X/Y.bin.gz`. Concurrent lookups share the load. There is no neighbor prefetch. The mod keeps compressed files under `cache/terrarium_expanded/coastline/<endpoint-id>/6/` and decoded masks in the weighted memory cache. The decoder runs once per memory cache miss. An evicted mask reloads from disk without a network request if the cached file is valid.

With structures enabled, Minecraft can sample distant biomes while locating strongholds. A terrain sample inside an active region can therefore require a mask before the player visits it. Earth worlds with structures disabled skip this initial search.

The game derives the region URL from the block coordinates. It never downloads `manifest.json`. The manifest is for release verification and inventory. The active GeoJSON rules control where the sampler consults OSM, independently of how many files are hosted. Extending coverage on the server alone leaves world generation unchanged.

## Decode cost

For the original 130-region sample above, the median mask is 39,960 bytes over the network and 703,750 bytes when uncompressed. At 100 Mbit/s, that difference saves about 53 ms of transfer time before accounting for request latency. The game retains the compressed file on disk.

On one Java 22 machine, a local comparison across all 130 Arctic masks used five warm-up rounds and 15 timed rounds. It measured decoding from memory, excluding disk, network and terrain generation. The 16 KiB gzip reader added a median of 0.83 ms per load compared with parsing the same uncompressed data. The 95th percentile of that difference was 3.09 ms. After loading, a group of 256 cached coastline lookups took a median of 0.019 ms. Hardware, cache pressure and shoreline complexity affect these timings.

## Publish the worldwide dataset

Serve the `osm-coastlines/v1/` directory containing `6/`, `NOTICE.txt`, `SOURCE.txt` and `manifest.json`. Keep the source ZIP outside it. The game caches files by URL and the CDN serves each object as immutable for a year. Coverage can grow within v1 when the existing files remain identical. Refresh the inventory and notice after adding regions. If a future update changes existing masks, use a fresh URL to keep caches consistent.

For a new mirror, build with `--world`, set `$env:COASTLINE_BUCKET` to the S3 origin bucket and confirm that the destination is empty. Serve the masks as gzip files with no HTTP `Content-Encoding` so the Java decoder receives the original compressed bytes. Upload the manifest last.

```powershell
$target = "s3://$env:COASTLINE_BUCKET/osm-coastlines/v1"
$options = @('--cache-control', 'public,max-age=31536000,immutable', '--checksum-algorithm', 'SHA256',
             '--no-guess-mime-type', '--no-follow-symlinks', '--no-overwrite', '--region', 'ca-central-1')
aws s3 cp build/coastline/world/v1/6/ "$target/6/" --recursive --exclude "*" --include "*.bin.gz" --content-type application/gzip @options
if ($LASTEXITCODE) { throw 'Mask upload failed' }
foreach ($name in 'NOTICE.txt', 'SOURCE.txt') {
    aws s3 cp "build/coastline/world/v1/$name" "$target/$name" --content-type 'text/plain; charset=utf-8' @options
    if ($LASTEXITCODE) { throw "Upload failed for $name" }
}
aws s3 cp build/coastline/world/v1/manifest.json "$target/manifest.json" --content-type application/json @options
if ($LASTEXITCODE) { throw 'Manifest upload failed' }
```

Download the release through CloudFront and compare the compressed sizes and SHA-256 hashes with the local manifest. Check the cache headers and both example regions. Use the directory above `6/` as the mirror URL.

## Format

Each `6/X/Y.bin.gz` contains one XYZ z6 square sampled at the z12 terrain resolution, 16,384 × 16,384 cells. The layout is independent of the selected recovery elevation zoom. Rows run eastward and are stored north to south. The first sample lies on the northwest corner of the square. Raster cell centers align with the integer global pixel coordinates used by `EarthGenConfig.blockToGeo`. At lower world zooms the resolver samples every second, fourth, eighth or sixteenth grid point.

1. Four ASCII bytes `TXC1`, then unsigned one-byte X and Y indices.
2. A 256 × 256 directory with one byte per 64 × 64 patch. Value 0 means all ocean, 1 all land and 2 mixed.
3. Only mixed patches have payloads. Each is 512 bytes in directory order, eight bytes per row and most significant bit first. A set bit means land.

The runtime checks the format, region identity, patch flags, exact decoded length and gzip checksum. A missing or invalid required region fails the lookup. It cannot silently create ocean. Only decoded regions in use enter the weighted recovery cache.
