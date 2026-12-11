# Integration API

Terrarium Expanded provides coordinates, tile geometry, physical measurements, and queries for its existing ecoregion data. The API is included in both Fabric and NeoForge builds for Minecraft 1.21.11.

All API types are in `com.github.intplex.earth`:

| Type | Use it for |
| --- | --- |
| `TerrariumAPI` | Find an Earth context from a chunk generator or an underlying Earth biome source. |
| `EarthContext` | Access that world's projection and query ecoregion names or mapped biomes. |
| `EarthProjection` | Convert Minecraft coordinates using that world's zoom; measure block and chunk footprints. |
| `EarthGeometry` | Static geographic and XYZ tile calculations, usable without an Earth world. |

Other mods own any additional datasets, downloads, and placement rules. Use these public types and their result records; tile services and caches are implementation details.

## Get started

Given the server-side `ServerLevel level` you want to query:

```java
import com.github.intplex.earth.TerrariumAPI;

var generator = level.getChunkSource().getGenerator();
var earth = TerrariumAPI.findEarthContext(generator);
if (earth.isEmpty()) {
    return; // This generator does not expose Terrarium's Earth biome source.
}
var context = earth.orElseThrow();
var projection = context.projection();
```

```mermaid
flowchart TD
    G["ChunkGenerator"] -->|"TerrariumAPI.findEarthContext(generator)"| C["EarthContext"]
    B["Underlying Earth BiomeSource"] -->|"TerrariumAPI.findEarthContextFromBiomeSource(source)"| C
    C -->|"projection()"| P["EarthProjection<br/>Coordinates, tiles and scale<br/>No downloads"]
    C -->|"Async queries"| D["Ecoregion names and mapped biomes<br/>May load ecoregion tiles"]
```

`findEarthContext(ChunkGenerator)` inspects the generator's exposed biome source. If a wrapper hides Terrarium's Earth biome source, supply its underlying Earth generator, or pass the underlying biome source to `findEarthContextFromBiomeSource(BiomeSource)`:

```java
var earth = TerrariumAPI.findEarthContextFromBiomeSource(underlyingBiomeSource);
```

Both discovery methods return `Optional<EarthContext>`, returning empty for a non-Earth biome source and throwing `NullPointerException` for a null argument. They perform no downloads or service initialization and do not change the active runtime. Wrappers must supply their underlying Earth generator or biome source; discovery does not unwrap them automatically.

For an optional integration, check that Terrarium is loaded **and its version supports this API** before loading your adapter. Compile against a compatible mod JAR, declare the supported version range where possible, and use Terrarium's runtime classes rather than bundling copies.

## EarthContext: ecoregion and biome queries

| Method | Returns | Purpose |
| --- | --- | --- |
| `projection()` | `EarthProjection` | The captured world's coordinate system and scale. |
| `sampleEcoregion(blockX, blockZ)` | `CompletionStage<Optional<EcoregionSample>>` | Ecoregion name and mapped biome in one query. |
| `getEcoregion(blockX, blockZ)` | `CompletionStage<Optional<String>>` | The dataset's `ECO_NAME` display name. |
| `getMappedBiome(blockX, blockZ)` | `CompletionStage<Optional<Holder<Biome>>>` | The source's base biome mapping, including its configured biome integrations. |

Queries load only ecoregion data, using Terrarium's shared cache and downloads. They require an active ecoregion service for the context's source and do not fetch elevation or surface water or generate chunks. The mapped biome is the base mapping before water, ocean-depth, and cave overrides.

```java
context.sampleEcoregion(blockX, blockZ).whenComplete((result, failure) -> {
    if (failure != null) {
        // Retry, defer generation, or apply your own fallback.
        return;
    }
    result.ifPresent(sample -> {
        var name = sample.ecoregionName(); // Optional<String>
        var biome = sample.mappedBiome(); // Optional<Holder<Biome>>
        // Use these values in your integration.
    });
});
```

| Outcome | Combined query (`sampleEcoregion`) |
| --- | --- |
| Outside Earth | Empty outer `Optional`; no fetching. |
| In bounds, recognized data | Present sample; name and biome are individually optional. |
| In bounds, unknown/no-data pixel | Present sample with empty fields. |
| Fetch failure, incompatible/unavailable service, or shutdown | Completes exceptionally with `TerrariumAPI.DataUnavailableException`. |

The convenience queries return empty for either an outside-Earth position or an absent field. Names are display text, not stable dataset identifiers.

Callbacks may run on the completing thread. Keep them short, schedule world changes on the appropriate Minecraft thread, and avoid blocking the main server or tile-loading threads. Cancelling one caller's future does not cancel shared fetching.

## EarthProjection: Minecraft coordinates and scale

Obtain this from `context.projection()`. It captures the source's world zoom; its methods perform no I/O and remain usable without active tile services.

| Method | Returns | Purpose |
| --- | --- | --- |
| `zoom()` | `int` | Earth world zoom (`8..12`). |
| `blockSpan()` | `int` | Total width and depth of Earth in blocks. |
| `blockToGeo(blockX, blockZ)` | `Optional<GeoCoordinates>` | Geographic position of a block origin. |
| `geoToBlock(latitude, longitude)` | `Optional<BlockCoordinates>` | Block containing a geographic position. |
| `chunkBounds(chunkX, chunkZ)` | `Optional<GeoBounds>` | Outer edges of a full 16×16-block chunk. |
| `blockBounds(minX, minZ, maxXExclusive, maxZExclusive)` | `Optional<GeoBounds>` | Outer edges of a block rectangle. |
| `chunkFootprint(chunkX, chunkZ)` | `Optional<FootprintMetrics>` | Chunk bounds, dimensions in metres, and area in m². |
| `blockFootprint(minX, minZ, maxXExclusive, maxZExclusive)` | `Optional<FootprintMetrics>` | The same measurements for a block rectangle. |
| `metersPerBlockAtGeo(latitude, longitude)` | `OptionalDouble` | Local horizontal metres per block at a geographic point. |
| `metersPerBlockAtBlock(blockX, blockZ)` | `OptionalDouble` | Local horizontal metres per block at a block origin. |
| `projectToTile(blockX, blockZ, tileZoom)` | `Optional<WebMercatorTilePosition>` | Block origin → standard XYZ tile and offsets within it. |
| `geoToTile(latitude, longitude, tileZoom)` | `Optional<WebMercatorTilePosition>` | Geographic point → XYZ tile, without rounding to a block first. |
| `tileBounds(tileZoom, tileX, tileY)` | `GeoBounds` | Geographic edges of a standard XYZ tile. |

**Coordinate rules:**

- Latitude and longitude are degrees. Minecraft X increases east; Minecraft Z increases south. Vertical Minecraft Y is separate from tile Y.
- Valid blocks are in `[-blockSpan()/2, blockSpan()/2)` on both axes. Outside-Earth inputs return empty. Geographic input must be finite, with longitude in `[-180, 180]` and latitude within approximately ±85.05112878°.
- `geoToBlock` uses flooring and clamps the global east/south endpoints to the last block. Exact origins returned by `blockToGeo` round-trip to the same block; arbitrary positions round-trip to block precision.
- Chunk arguments are in chunks; rectangle arguments are in blocks. Rectangle minima are inclusive and maxima exclusive. Empty/reversed block rectangles throw `IllegalArgumentException`; rectangles outside Earth return empty.

Real-world horizontal sizes at the equator are approximately:

| World zoom | Metres per block | Width of 160 blocks |
| --- | ---: | ---: |
| 8 | 611.50 m | 97.84 km |
| 9 | 305.75 m | 48.92 km |
| 10 | 152.87 m | 24.46 km |
| 11 | 76.44 m | 12.23 km |
| 12 | 38.22 m | 6.11 km |

Local scale varies with latitude: multiply the equatorial scale by `cos(latitude)` for local metres per block. Use `blockFootprint` or `chunkFootprint` for dimensions and area over an actual extent, accounting for the changing scale across it.

## EarthGeometry: geographic calculations without a world

These methods are static, perform no I/O, and need no generator or active services. Import `com.github.intplex.earth.EarthGeometry` to use them.

| Static method | Returns | Purpose |
| --- | --- | --- |
| `geoToTile(latitude, longitude, tileZoom)` | `Optional<WebMercatorTilePosition>` | Geographic point → XYZ tile and offsets. |
| `tileBounds(tileZoom, tileX, tileY)` | `GeoBounds` | Geographic edges of a standard XYZ tile. |
| `tileRange(bounds, tileZoom)` | `Optional<TileRange>` | Compact range of all tiles covering a geographic rectangle. |
| `measure(bounds)` | `Optional<FootprintMetrics>` | Geographic rectangle → dimensions in metres and area in m². |
| `metersPerPixel(latitude, longitude, tileZoom, tileSize)` | `OptionalDouble` | Local horizontal metres per dataset pixel; `tileSize` is the image dimension. |
| `distanceMeters(startLatitude, startLongitude, endLatitude, endLongitude)` | `OptionalDouble` | Shortest great-circle distance, including across the antimeridian. |

`measure` and `distanceMeters` accept latitudes up to ±90°. Tile operations and pixel scale use the Mercator limit, `MAX_MERCATOR_LATITUDE` (approximately ±85.05112878°). Longitudes must be in `[-180, 180]` and all coordinates finite.

Measurements use a sphere with radius `EARTH_RADIUS_METERS = 6_378_137.0` and circumference `EQUATORIAL_CIRCUMFERENCE_METERS`. They describe horizontal ground scale; terrain slopes, ellipsoidal surveying, and Minecraft's vertical scaling are outside this model.

## Tile coordinates and your fetcher

Dataset `tileZoom` (`0..30`) is independent of Earth world zoom (`8..12`). XYZ tile X increases east and tile Y increases south. `u` and `v` are offsets within a tile, both in `[0, 1)`:

```text
                 east: Minecraft +X / tile X / u →
    northwest    +-----------------------------+
    u=0, v=0     |                             |
                 |            tile             |
                 |                             |
                 +-----------------------------+
                 ↓ south: Minecraft +Z / tile Y / v
```

```java
projection.projectToTile(blockX, blockZ, datasetZoom).ifPresent(tile -> {
    // Your fetcher chooses its URL, usually /{zoom}/{tileX}/{tileY}.
    int pixelX = (int) Math.floor(tile.u() * imageWidth);
    int pixelY = (int) Math.floor(tile.v() * imageHeight);
    // Fetch and sample your dataset using the address and pixel coordinates.
});
```

For a whole area, call `EarthGeometry.tileRange(bounds, datasetZoom)`. Its maximum tile indices are **inclusive**; check `tileCount()` against your fetch budget before iterating. No list is allocated and no tiles are fetched. For a TMS source, derive its reversed row as `(1L << zoom) - 1 - tileY`.

Tile bounds share edges. Points on internal east/south edges belong to the neighboring tile; range coverage excludes an exact east/south boundary from adding that neighbor. The global +180°/southern Mercator endpoints select the final tile with offset `Math.nextDown(1.0)`.

## Result records

Record fields below are accessed with methods, for example `point.latitude()`.

| Record | Fields and meaning |
| --- | --- |
| `EarthProjection.GeoCoordinates` | `latitude`, `longitude` in degrees. |
| `EarthProjection.BlockCoordinates` | `x`, `z` in blocks. |
| `EarthProjection.GeoBounds` | `westLongitude`, `southLatitude`, `eastLongitude`, `northLatitude` in degrees; no antimeridian wrapping. |
| `EarthProjection.WebMercatorTilePosition` | `zoom`, `tileX`, `tileY`, `u`, `v`. |
| `EarthGeometry.TileRange` | `zoom`, `minTileX`, `minTileY`, `maxTileX`, `maxTileY`; `tileCount()` returns a `long`. |
| `EarthGeometry.FootprintMetrics` | `bounds`, `northSouthMeters`, `eastWestMetersAtCenterLatitude`, `areaSquareMeters`. Height follows a meridian; width follows the middle parallel; area integrates the varying width. |
| `EarthContext.EcoregionSample` | `ecoregionName` (`Optional<String>`), `mappedBiome` (`Optional<Holder<Biome>>`). |

## Invalid inputs and lifetime

- Invalid geographic points return empty. `measure` accepts zero extents; reversed/out-of-globe bounds return empty. `tileRange` requires positive area within Mercator bounds and returns empty otherwise.
- Invalid tile zooms/addresses or nonpositive image dimensions throw `IllegalArgumentException`. `measure(null)` and `tileRange(null, zoom)` throw `NullPointerException` for a valid zoom.
- Reacquire the context after a world or registry reload: captured biome holders belong to that registry lifetime. Geometry remains independent of runtime services; queries require a compatible active source.
- Shutdown completes pending queries with a result or failure. Contexts reuse Terrarium's services and caches rather than creating their own.
