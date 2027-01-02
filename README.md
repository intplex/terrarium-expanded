# Terrarium Expanded

Bring the Earth into Minecraft with real-world terrain, biome-driven landcover, and configurable world scale.

Terrarium Expanded includes integrations for:

- Biomes O' Plenty
- Regions Unexplored
- Nature's Spirit
- Datapacks that increase the world's minimum or maximum Y level

Mod developers can use the **[integration API](documentation/INTEGRATION_API.md)** for Earth coordinates,
XYZ tile addressing, and elevation-free ecoregion and mapped-biome queries.

Contributors can inspect production terrain without running Minecraft using the
**[visual testing pipeline](documentation/visualtest/README.md)**, then verify
selected locations with a headless server or graphical camera views.

Java contributors should follow the **[Java quality guide](documentation/JAVA_QUALITY.md)**
for formatting, minimal style checks and Error Prone bug detection through Gradle.

> [!IMPORTANT]
> **Requirements**
> - Minecraft `1.21.11`
> - Java `21+`
> - A live internet connection during world generation and exploration
>
> **Terrarium Expanded fetches three live remote data sources:**
> - Terrain tiles
> - Surface-water tiles
> - Ecoregion tiles
>
> If those services are unavailable or blocked, world generation quality and completeness will degrade.

## Running a Server

See the **[server-owner setup guide](documentation/SERVER_SETUP.md)** for installation, preset customization,
all generation options, and troubleshooting on Fabric and NeoForge.

Set `level-type=terrarium_expanded:earth` in `server.properties` for every new Earth world.
For custom settings, download the **server-earth datapack ZIP** from the matching
[release](https://github.com/intplex/terrarium-expanded/releases), install it before creating the world,
and edit its preset JSON. The enabled pack replaces the mod's defaults; the level type stays the same.
The preset includes every option and an offline JSON Schema.
Generation settings are saved with the world; changes to presets apply to new worlds.

## What The Mod Does

Terrarium Expanded generates an Earth-shaped overworld from real map data instead of vanilla noise alone.

- Terrain comes from AWS Terrarium elevation tiles.
- Land biomes come from reduced WWF ecoregion tiles.
- Inland water uses global surface-water seasonality data.
- Ocean biome temperature is tiered using bundled WOA23 sea-surface temperature data.

You can also choose different zoom levels, which change the playable world's total size and the approximate real-world distance represented by each block.

## Screenshot Gallery

Primary gallery below uses the vanilla biome integration at `z=10`.

### San Francisco

![San Francisco at z=10](documentation/vanilla%20%28z=10%29/1.%20San%20Francisco.png)

### Mt. Fuji

![Mt. Fuji at z=10](documentation/vanilla%20%28z=10%29/3.%20Mt.%20Fuji.png)

### Strait of Gibraltar

![Strait of Gibraltar at z=10](documentation/vanilla%20%28z=10%29/7.%20Straight%20of%20Gibraltar.png)

### Montreal

![Montreal at z=10](documentation/vanilla%20%28z=10%29/8.%20Montreal.png)

### Grand Canyon

![Grand Canyon at z=10](documentation/vanilla%20%28z=10%29/9.%20Grand%20Canyon.png)

More screenshots and alternate biome-integration galleries are indexed in [documentation/readme.md](documentation/readme.md).

## World Size / Zoom Levels

Higher zoom means a much larger playable world with finer real-world detail, but also heavier generation cost and more remote tile fetches.

| Zoom | World Size (blocks) | Approx. Scale | Guidance |
| --- | --- | --- | --- |
| `8` | `65,536 x 65,536` | `~611.50 m/block` | Broad regional scale, fastest option |
| `9` | `131,072 x 131,072` | `~305.75 m/block` | Large world, lighter runtime cost |
| `10` | `262,144 x 262,144` | `~152.87 m/block` | Good default balance for exploration |
| `11` | `524,288 x 524,288` | `~76.44 m/block` | Finer terrain detail, heavier generation |
| `12` | `1,048,576 x 1,048,576` | `~38.22 m/block` | Maximum scale and detail, slowest uncached exploration |

## Requirements

- Minecraft `1.21.11`
- Java `21+`
- Internet access while generating or exploring Earth worlds

The mod depends on live requests for:

- terrain tiles
- surface-water tiles
- ecoregion tiles

These datasets are configurable in the Earth preset editor, but the default experience assumes the public tile services are reachable.

## Performance Expectations

Performance can be poor when the game has to generate many chunks quickly or enter uncached regions for the first time.

- Generating many new chunks in a short period may be slow.
- Entering uncached regions may stutter while remote data is fetched and stored in the local cache.
- Higher zoom levels are the most expensive.
- First-time exploration is usually the worst-case path.

As the world generates, the mod caches terrain, surface-water, ecoregion and coastline files locally. Minecraft can query distant biomes during startup, so a file can enter the cache before you visit its region. Deleting the cache requires downloading the files again.

Once tiles are cached locally, revisiting the same regions should be smoother.

## Tile outages

Transient tile download failures (connection errors, timeouts, HTTP 408/429, and server
errors) receive an initial request plus five retries. Retry delays use exponential
backoff with jitter: 0.5–1, 1–2, 2–4, 4–8, and 8–16 seconds. Permanent HTTP errors
such as 404/410 are not retried.

If required data remains unavailable, affected chunk generation is cancelled and
dependent requests are released. Incomplete chunks are not marked generated or
saved with placeholder terrain. Tile failures are handled without triggering
Minecraft's fatal generation handler; unrelated programming errors still surface.
If a dimension tick requires an unavailable chunk, the remainder of that dimension's
tick is skipped and a rate-limited warning is logged. Other dimensions, networking,
console commands and saving continue.

After connectivity returns, move far enough away to unload the affected area and
return, or reload the world. Retrying uses a fresh chunk rather than rerunning a
partially completed generation step. Keep the downloaded tile cache.

This uses Minecraft's existing pending generation futures, `ChunkResult.Fail`,
task cancellation, and persisted `ProtoChunk` generation stages. Tile failure
information is typed; error text and arbitrary exception cause chains are not
used to identify outages. There is no new saved "failed" status or background
retry queue: after a restart, Minecraft loads the last safely saved stage (or
starts a missing chunk) and requests the remaining generation normally.

Developers can run the isolated, transformed-scheduler checks with
`./gradlew :fabric:runOutageTest :neoforge:runOutageTest`. These test processes exit
before opening a world; ordinary unit tests run with `./gradlew :common:test`.

For the full save/reload regression, run
`python scripts/test_world_outage.py --loader all --java-home <Java-21-or-newer>`.
Use `--loader neoforge` or `--loader fabric` to test one loader, and optionally
`--gradle-user-home <cache-directory>`. Dependencies must already be cached because
the runner uses Gradle offline mode. It starts disposable local servers under each
loader's `build/world-outage-tests/<run-id>/` and retains their logs and saves.

The suite first disables the outage guards in generated resources and requires
the original generation crash after six failed HTTP requests. It then restores
the fix, repeats the outage, and checks that the server keeps ticking and shuts
down without overwriting a previously saved generation stage. A third process
opens that same world with the local tile endpoint restored, verifies an existing
block edit survived, and requires the failed chunk to fetch data again and reach
`FULL`. The test injects the tile dependency into one distant chunk of a flat
world, including a partial block mutation before failure; it uses the real HTTP,
retry, sampling, generation, and region-file paths without external tile services.

## Runtime Performance Config

Terrarium Expanded reads runtime tuning from:

- `<gameDir>/config/terrarium-expanded.properties`

If the file is missing, the mod writes a commented template with the built-in low-memory defaults.
Existing files are preserved. Restart after editing runtime settings.

Supported keys:

- `memory.total_budget_mb` (default `96`)
- `memory.tiles_budget_percent` (default `85`)
- `memory.tile_ttl_seconds` (default `120`, `0` disables TTL)
- `memory.snapshot_ttl_seconds` (default `120`, `0` disables TTL)
- `memory.local_chunk_entries` (default `16`)
- `memory.local_biome_entries` (default `4`)
- `memory.local_idle_seconds` (default `10`, `0` disables idle clear)
- `io.shared_tile_threads` (default `4`)
- `tiles.terrain.prefetch_radius` (default `0`)
- `tiles.recovery.prefetch_radius` (default `0`)
- `tiles.surface_water.prefetch_radius` (default `0`)
- `tiles.ecoregion.prefetch_radius` (default `0`)

Configure inland water in the preset JSON using `inland_water.enabled` and
`inland_water.min_water_months`. These generation settings are saved with the world. See the
[Earth options reference](documentation/SERVER_SETUP.md#earth-options).

Legacy cache-entry keys from older versions are no longer supported and are ignored.

## Terrain Recovery Rules (GeoJSON)

The runtime merges the following GeoJSON recovery rules at startup.

- bundled data: `data/terrarium_expanded/terrain/bad_tile_recovery.geojson`
- optional external override: `<gameDir>/config/bad_tile_recovery.geojson`

Rules use GeoJSON `FeatureCollection` entries with `Polygon` or `MultiPolygon` geometries in WGS84 lon/lat.
Each named resolver validates its `properties.settings` object at startup. The required
`source_zoom` must be lower than the target zooms. `min_target_zoom` and `max_target_zoom`
default to 9 and 12. Sources start at zoom 6. Earth world zooms remain 8–12.

- `"resolver": "bathymetry"` applies to whole intersecting tiles and is the default for older files.
- `"resolver": "osm_coastline"` uses the OSM land mask inside the polygon and takes precedence over
  tile-wide recovery. The Canadian Arctic uses zoom 6 for depth.

In the Earth world editor, open **Advanced → Source URLs → OSM Coastline Base URL** to select a
mirror. The server preset uses `coastline_base_url`. CloudFront hosts the full Web Mercator grid.
The default rules request masks only for terrain samples in the Canadian Arctic. All world zooms
share the same regional files. The mod caches them individually and never fetches a manifest.

For a machine-wide override, set `tiles.coastline.base_url` in
`config/terrarium-expanded.properties` or set `TERRARIUM_COASTLINE_BASE_URL`. The properties file
takes precedence. Set `tiles.coastline.base_url=` to use ordinary bathymetry instead.

Within each resolver the lowest matching `source_zoom` wins. See the [recovery rules](documentation/WORLDGEN.md#regional-terrain-recovery)
and [coastline data guide](tools/coastline/README.md) before extending coverage.

Memory-oriented baseline profile (good starting point for modpacks):

```properties
memory.total_budget_mb=96
memory.tiles_budget_percent=85
memory.tile_ttl_seconds=90
memory.snapshot_ttl_seconds=90
memory.local_chunk_entries=8
memory.local_biome_entries=4
memory.local_idle_seconds=5
io.shared_tile_threads=4
tiles.terrain.prefetch_radius=0
tiles.recovery.prefetch_radius=0
tiles.surface_water.prefetch_radius=0
tiles.ecoregion.prefetch_radius=0
```

## Data Sources

Terrarium Expanded currently uses:

- Terrarium elevation tiles for terrain height
- [OSM coastline masks](tools/coastline/README.md) derived from [© OpenStreetMap contributors](https://www.openstreetmap.org/copyright), licensed under [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/)
- Global surface-water seasonality tiles for inland water detection
- Reduced WWF ecoregion tiles for land biome selection
- WOA23 mean annual sea-surface temperature as a bundled runtime data layer for ocean biome tiering

| Data | Default endpoint |
| --- | --- |
| Terrain | `https://elevation-tiles-prod.s3.amazonaws.com/terrarium` |
| Ecoregions | `https://d127t6piqu53ls.cloudfront.net/tiles-reduced` |
| OSM coastlines | `https://d127t6piqu53ls.cloudfront.net/osm-coastlines/v1` |
| Surface water | `https://storage.googleapis.com/global-surface-water/tiles2021/seasonality` |

## Current Caveats

- AWS Terrarium source data can contain spikes or odd terrain artifacts.
- Those artifacts can become more noticeable at higher zoom levels.
- Remote-data availability directly affects first-time world generation quality and responsiveness.

For implementation details, see [documentation/WORLDGEN.md](documentation/WORLDGEN.md).

## Development / Local Build

Build from the repo root with:

```powershell
.\gradlew build
```

The project targets Architectury with both Fabric and NeoForge enabled.

## Full Documentation Gallery

### Vanilla (`z=10`)

#### San Francisco

`37.786374, -122.462042`

![San Francisco at z=10](documentation/vanilla%20%28z=10%29/1.%20San%20Francisco.png)

#### Lake Como

`45.794153, 9.053021`

![Lake Como at z=10](documentation/vanilla%20%28z=10%29/2.%20Lake%20Como.png)

#### Mt. Fuji

`35.114543, 138.680079`

![Mt. Fuji at z=10](documentation/vanilla%20%28z=10%29/3.%20Mt.%20Fuji.png)

#### Brisbane

`-27.343835, 153.159104`

![Brisbane at z=10](documentation/vanilla%20%28z=10%29/4.%20Brisbane.png)

#### Fernando Po

`3.486905, 8.559661`

![Fernando Po at z=10](documentation/vanilla%20%28z=10%29/5.%20Fernando%20Po.png)

#### Aden

`12.745366, 45.011938`

![Aden at z=10](documentation/vanilla%20%28z=10%29/6.%20Aden.png)

#### Strait of Gibraltar

`35.979335, -5.368864`

![Strait of Gibraltar at z=10](documentation/vanilla%20%28z=10%29/7.%20Straight%20of%20Gibraltar.png)

#### Montreal

`45.421641, -73.558653`

![Montreal at z=10](documentation/vanilla%20%28z=10%29/8.%20Montreal.png)

#### Grand Canyon

`36.096309, -112.121206`

![Grand Canyon at z=10](documentation/vanilla%20%28z=10%29/9.%20Grand%20Canyon.png)

### Biomes O' Plenty (`z=10`)

#### San Francisco

`37.786374, -122.462042`

![San Francisco at z=10](documentation/biomes-o-plenty%20%28z=10%29/1.%20San%20Francisco.png)

#### Lake Como

`45.794153, 9.053021`

![Lake Como at z=10](documentation/biomes-o-plenty%20%28z=10%29/2.%20Lake%20Como.png)

#### Mt. Fuji

`35.114543, 138.680079`

![Mt. Fuji at z=10](documentation/biomes-o-plenty%20%28z=10%29/3.%20Mt.%20Fuji.png)

#### Brisbane

`-27.343835, 153.159104`

![Brisbane at z=10](documentation/biomes-o-plenty%20%28z=10%29/4.%20Brisbane.png)

#### Fernando Po

`3.486905, 8.559661`

![Fernando Po at z=10](documentation/biomes-o-plenty%20%28z=10%29/5.%20Fernando%20Po.png)

#### Aden

`12.745366, 45.011938`

![Aden at z=10](documentation/biomes-o-plenty%20%28z=10%29/6.%20Aden.png)

#### Strait of Gibraltar

`35.979335, -5.368864`

![Strait of Gibraltar at z=10](documentation/biomes-o-plenty%20%28z=10%29/7.%20Straight%20of%20Gibraltar.png)

#### Montreal

`45.421641, -73.558653`

![Montreal at z=10](documentation/biomes-o-plenty%20%28z=10%29/8.%20Montreal.png)

#### Grand Canyon

`36.096309, -112.121206`

![Grand Canyon at z=10](documentation/biomes-o-plenty%20%28z=10%29/9.%20Grand%20Canyon.png)

### Biomes O' Plenty (`z=12`)

#### Grand Canyon

`36.096309, -112.121206`

![Grand Canyon at z=12](documentation/biomes-o-plenty%20%28z=12%29/Grand%20Canyon.png)
