# Integrating with Terrarium Expanded

The integration API provides reusable geographic geometry, Earth-to-Minecraft coordinate mapping, physical footprint measurements, and asynchronous access to Terrarium's existing ecoregion data. It is included in both Fabric and NeoForge mod JARs for Minecraft 1.21.1. Consumers retain ownership of additional datasets, downloads, scheduling, and generation rules.

The supported types are `com.github.intplex.earth.EarthGeometry`, `TerrariumAPI`, its returned `EarthContext` and `EarthProjection`, and their result records. Tile services, runtime profiles, caches, and other implementation classes are not part of that contract.

## Geometry without an Earth world

`EarthGeometry` is a static utility. Other mods can use it without a generator, Earth world, server, or initialized tile services. Its methods perform no I/O. Terrarium's compatible mod JAR still needs to be present before loading classes that reference it.

```java
import com.github.intplex.earth.EarthGeometry;

var tile = EarthGeometry.geoToTile(latitude, longitude, datasetZoom);
var bounds = EarthGeometry.tileBounds(tileZoom, tileX, tileY);
var coverage = EarthGeometry.tileRange(bounds, datasetZoom);
var footprint = EarthGeometry.measure(bounds);
var pixelScale = EarthGeometry.metersPerPixel(latitude, longitude, datasetZoom, imageSize);
var distance = EarthGeometry.distanceMeters(latitudeA, longitudeA, latitudeB, longitudeB);
```

`geoToTile` preserves the supplied geographic position; it does not first quantize it to a Minecraft block. `tileBounds` returns the geographic edges of a standard XYZ tile. `metersPerPixel` returns local horizontal ground metres per image pixel. `distanceMeters` returns the shortest great-circle distance in metres and accepts the whole globe, including latitudes up to ±90° and crossings of the antimeridian.

`measure` accepts a non-wrapping `GeoBounds` with finite latitudes in ±90° and longitudes in ±180°. West must not exceed east, and south must not exceed north; invalid bounds return empty. Zero-width or zero-height bounds are valid. Its `FootprintMetrics` record provides:

- `bounds`: the geographic rectangle measured.
- `northSouthMeters`: its meridional height.
- `eastWestMetersAtCenterLatitude`: its east-west width along the parallel at the rectangle's middle latitude.
- `areaSquareMeters`: its spherical surface area, `R² × Δlongitude × (sin(north) − sin(south))`, with angles in radians. It is not the product of the two reported dimensions.

The physical model uses a sphere of radius 6,378,137 metres and the corresponding `EQUATORIAL_CIRCUMFERENCE_METERS`. These are approximate horizontal ground measurements, not WGS84 ellipsoidal geodesics, terrain-slope distances, or Minecraft's nonlinear vertical height scaling. Web Mercator's projection and local ground-resolution relationship are described in the [Microsoft tile-system documentation](https://learn.microsoft.com/en-us/bingmaps/articles/bing-maps-tile-system) and [PROJ's Web Mercator documentation](https://proj.org/en/stable/operations/projections/webmerc.html).

Tile operations accept zooms `0..30`; invalid zooms, invalid tile addresses, and non-positive image sizes throw `IllegalArgumentException`. Invalid geographic positions return empty results. `geoToTile` and `metersPerPixel` use `MAX_MERCATOR_LATITUDE`, approximately ±85.05112878°, rather than accepting polar positions. `measure(null)` and `tileRange(null, zoom)` throw `NullPointerException`.

## Finding the Earth context

Keep Terrarium optional: before loading an adapter class that references its API, check that `terrarium_expanded` is loaded **and that its installed release supports this API**. Mod presence alone is insufficient: an older release may not contain these classes. Declare the supported release range in your loader's optional-dependency metadata where possible, and enforce the same compatibility check before loading the adapter. Compile against a matching supported Terrarium mod JAR, and let the installed Terrarium supply these classes at runtime; do not bundle a second copy.

```java
import com.github.intplex.earth.TerrariumAPI;

// Given the server-side ServerLevel being queried:
var generator = level.getChunkSource().getGenerator();
var earth = TerrariumAPI.findEarthContext(generator);
if (earth.isEmpty()) {
    return; // Apply the consumer's ordinary non-Earth behavior.
}
var context = earth.orElseThrow();
var projection = context.projection();
```

Discovery checks the supplied generator's biome source. A wrapper exposing Terrarium's source works without being a vanilla noise generator. When a wrapper hides that source, pass its underlying Earth generator instead. Terrarium does not reflect into other mods or register mod-specific hooks.

Discovery neither initializes tile services nor downloads data. The context captures its source's zoom and resolved biome mapping; changing global zoom does not change an existing projection.

## Geographic coordinates and block footprints

```java
var location = projection.blockToGeo(blockX, blockZ);
var block = projection.geoToBlock(latitude, longitude);
var chunkBounds = projection.chunkBounds(chunkX, chunkZ);
var blockBounds = projection.blockBounds(minBlockX, minBlockZ, maxBlockXExclusive, maxBlockZExclusive);
var chunkMetrics = projection.chunkFootprint(chunkX, chunkZ);
var blockMetrics = projection.blockFootprint(minBlockX, minBlockZ, maxBlockXExclusive, maxBlockZExclusive);
var scaleAtLocation = projection.metersPerBlockAtGeo(latitude, longitude);
var scaleAtBlock = projection.metersPerBlockAtBlock(blockX, blockZ);
```

- Latitude and longitude are degrees. Minecraft X increases east and Z increases south; vertical Minecraft Y is not a geographic coordinate.
- `projection.zoom()` is the Earth world zoom, currently `8..12`. `blockSpan()` is the map's total width and depth in blocks; valid block positions are in `[-blockSpan()/2, blockSpan()/2)` on each axis.
- Integer block positions represent block origins. Exact origins returned by `blockToGeo` convert back to the same block with `geoToBlock`. Other geographic positions select a block by flooring, so arbitrary geographic points round-trip only to block precision.
- Earth uses Web Mercator latitude limits, approximately ±85.05112878°. Out-of-bounds blocks or geographic inputs produce empty results; geographic inputs must be finite. The ±180° longitude endpoints are accepted, with the eastern endpoint selecting the final valid block.
- `GeoBounds` provides `westLongitude`, `southLatitude`, `eastLongitude`, and `northLatitude`. Block rectangles use inclusive minimum coordinates and exclusive maximum coordinates. Both extents must be positive; reversed or zero block extents throw `IllegalArgumentException`. Rectangles outside the Earth extent return empty.
- Chunk coordinates are in chunks, while rectangle coordinates are in blocks. Chunk bounds describe the complete 16×16-block footprint between outer edges, including the world's final east and south edges. Invalid chunk coordinates return empty rather than wrapping.
- `blockFootprint` and `chunkFootprint` return `EarthGeometry.FootprintMetrics` for the corresponding bounds. They describe a geographic footprint, without fetching any dataset or terrain.

`metersPerBlockAtGeo` and `metersPerBlockAtBlock` report the local horizontal scale at a point. At the equator it is approximately 611.496226 m/block at world zoom 8 and 38.218514 m/block at world zoom 12; at latitude 60° the scale is half the equatorial value. A large rectangle's scale changes across its north-south extent, so use footprint measurements when summarizing an area.

For example, a CityWorld 10×10-chunk PlatMap occupies 160×160 Minecraft blocks. Its equatorial width at zoom 8 is approximately 97.8 km. The API can report that footprint and help the consumer choose an appropriate physical scale:

```java
int minBlockX = Math.multiplyExact(platOriginChunkX, 16);
int minBlockZ = Math.multiplyExact(platOriginChunkZ, 16);
var platMetrics = projection.blockFootprint(
    minBlockX, minBlockZ, Math.addExact(minBlockX, 160), Math.addExact(minBlockZ, 160)
);
platMetrics.ifPresent(footprint -> {
    double widthMeters = footprint.eastWestMetersAtCenterLatitude();
    double areaSquareMeters = footprint.areaSquareMeters();
    // Choose the consumer's aggregation or district policy for this physical footprint.

    var coverage = EarthGeometry.tileRange(footprint.bounds(), datasetZoom).orElseThrow();
    if (coverage.tileCount() > tileBudget) {
        return; // Defer or select a coarser dataset zoom according to the consumer's policy.
    }
    for (int tileX = coverage.minTileX(); tileX <= coverage.maxTileX(); tileX++) {
        for (int tileY = coverage.minTileY(); tileY <= coverage.maxTileY(); tileY++) {
            // Fetch/decode through the consumer's own bounded asynchronous pipeline.
        }
    }
});

var localScale = projection.metersPerBlockAtBlock(
    Math.addExact(minBlockX, 80), Math.addExact(minBlockZ, 80)
);
if (localScale.isPresent()) {
    double radiusInBlocks = 1000.0 / localScale.getAsDouble();
    // Approximate a 1 km horizontal radius at this location in the consumer's planner.
}
```

These measurements and conversions do not shrink a fixed 160-block PlatMap or alter another mod's layout. The consumer must apply the reported scale to its own placement, sampling, and planning rules.

## Feeding an XYZ tile fetcher

```java
var position = projection.projectToTile(blockX, blockZ, datasetZoom);
if (position.isPresent()) {
    var tile = position.orElseThrow();
    // Fetch the consumer's URL using tile.zoom(), tile.tileX(), tile.tileY().
    // For an image of width/height tileSize:
    int pixelX = (int) Math.floor(tile.u() * tileSize);
    int pixelY = (int) Math.floor(tile.v() * tileSize);
}

// Geographic input can also be used directly, without a Minecraft block round trip:
var geographicPosition = EarthGeometry.geoToTile(latitude, longitude, datasetZoom);
// Equivalent convenience methods are available on an existing projection:
var samePosition = projection.geoToTile(latitude, longitude, datasetZoom);
var geographicTileBounds = projection.tileBounds(datasetZoom, tileX, tileY);
```

This uses standard XYZ addressing, normally `/{z}/{x}/{y}`, with tile Y increasing southward from the northwest. Requested dataset zoom is independent of Earth world zoom; `0..30` is supported, with invalid zoom arguments rejected. Higher dataset zoom does not create finer Minecraft block positions.

Offsets `u` and `v` are fractions in `[0, 1)` within the tile. They work with different image dimensions. Sources using the corresponding reversed-Y convention can derive `tmsY = (1L << zoom) - 1 - tileY`; URL construction and source-specific conventions belong to the consumer.

`tileBounds` includes all four bounding edges, so adjacent tiles share their edge coordinates. Address ownership follows the northwest origin: a point on an internal eastern or southern edge belongs to the adjacent tile. The outer longitude +180° and the southern Mercator limit select the final tile with the within-tile offset `Math.nextDown(1.0)`, keeping pixel selection within the image. Do not expect both corners of a tile's closed bounds to address that same tile.

For area coverage, `EarthGeometry.tileRange(bounds, datasetZoom)` returns an optional compact `TileRange` with `zoom`, `minTileX`, `minTileY`, `maxTileX`, and `maxTileY`. Both maximum indices are **inclusive**. Its `long tileCount()` lets the caller check a fetch budget before iterating, as in the PlatMap example above. The helper allocates no tile list and performs no fetching.

Range coverage includes the west and north edges; an east or south edge exactly on a tile boundary does not add the neighboring tile. Bounds ending at longitude +180° or the southern Mercator limit still include the final tile. Invalid, reversed, zero-area, or non-Mercator bounds return empty. This differs from `measure`, which also accepts whole-globe latitudes and zero-area rectangles.

Point and range helpers describe standard external XYZ tiles, without exposing Terrarium's internal grouped 1024-pixel ecoregion tile layout. CityWorld can use them in its own fetcher without registering callbacks with Terrarium.

## Asynchronous ecoregion and mapped-biome queries

```java
context.sampleEcoregion(blockX, blockZ).thenAccept(result -> {
    result.ifPresent(sample -> {
        sample.ecoregionName().ifPresent(name -> {
            // Use the real-world ecoregion's display name.
        });
        sample.mappedBiome().ifPresent(biome -> {
            // Use the source's base mapped Holder<Biome>.
        });
    });
});

// Convenience queries use the same sampling and cache path:
var ecoregion = context.getEcoregion(blockX, blockZ);
var mappedBiome = context.getMappedBiome(blockX, blockZ);
```

These methods return completion stages. Uncached queries load only ecoregion tiles, using Terrarium's existing retries, cache, and shared in-flight requests. They do not fetch elevation or surface-water data or generate chunks. Cancelling one consumer's future does not cancel another consumer's shared download.

`getEcoregion` returns the bundled dataset's `ECO_NAME`, such as `Changjiang Plain evergreen forests`. Treat this as a display name rather than a permanent identifier.

`getMappedBiome` returns the base color-to-biome mapping selected for that Earth source, including its configured biome integration and installed biome mods. It is not the final generated biome: ocean depth/temperature, inland-water overrides, and underground placement are excluded. In particular, an unmapped ocean pixel does not cause an elevation fetch to choose an ocean biome.

Outside Earth bounds, the combined query returns an empty outer result. An in-bounds pixel with no recognized region or mapping still returns a sample, with the corresponding fields empty. Convenience queries return empty for either case.

Download/decoding failures, incompatible runtime sources, and service shutdown complete exceptionally with `TerrariumAPI.DataUnavailableException`. They do not become empty regions or substitute biomes. Consumers decide whether to retry, defer generation, or apply a deliberate fallback; temporary failures should not silently finalize missing cities.

Completion callbacks can execute on the completing thread. Keep callbacks short, use your own executor for expensive work, and dispatch Minecraft world changes to the appropriate server or generation thread. Avoid joining an incomplete result on the main server thread or a tile-loading thread. Normal completion-stage composition supplies callbacks without a separate Terrarium hook system.

## Runtime lifetime and caches

Coordinate conversions remain usable independently of runtime state. Data queries require an active Terrarium ecoregion service whose normalized source URL matches the captured source. They do not initialize services or switch the active Earth profile. A source change or shutdown can therefore make data unavailable to a retained context.

Reacquire the context from the appropriate active Earth generator after a world or registry reload, even if the source URL and zoom remain unchanged. The context captures resolved `Holder<Biome>` values belonging to that source's registry lifetime; a compatible tile service does not refresh those holders. Do not retain biome holders across registry or world lifetimes.

In-flight queries always complete with a result or failure when their service closes. Repeated queries share the active cache; API objects do not create extra thread pools or caches.

Ecoregion disk caches are isolated by normalized source URL. Existing unnamespaced cache files are left untouched and are not reused, so the first lookup after upgrading may download ecoregion tiles again. Terrain and surface-water cache formats are unaffected.
