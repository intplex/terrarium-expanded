# Shared terrain sampling

`TerrainService.chunkViewAt(x, z)` provides an internal read-only `TerrainChunkView`
over the same cached 16 by 16 snapshot used by world generation. Acquire one view
per touched chunk and read all required fields from it. The view is the snapshot
itself: acquisition creates no wrapper, and column reads allocate no objects.
Minecraft libraries must be on the classpath, but sampling needs no running client,
server, level or chunk. Service bootstrap and the effective Earth profile remain
the caller's responsibility. The standalone preview worker is a separate feature.

```java
TerrainChunkView view = TerrainService.chunkViewAt(minX, minZ);
// Clip the requested half-open rectangle to this chunk before visiting it.
int x0 = Math.max(minX, view.chunkMinX());
int z0 = Math.max(minZ, view.chunkMinZ());
int x1 = Math.min(maxXExclusive, view.chunkMinX() + 16);
int z1 = Math.min(maxZExclusive, view.chunkMinZ() + 16);
for (int z = z0; z < z1; z++) {
    for (int x = x0; x < x1; x++) {
        if (!view.inBounds(x, z)) continue;
        int terrainY = view.terrainY(x, z);
        int bedY = view.effectiveSolidTopY(x, z);
        // Consume typed fields here; image rows run east along X.
    }
}
```

Coordinates are world block coordinates, including negatives. Snapshot storage
is X-major (`localX * 16 + localZ`); callers should use the accessors, never assume
that storage has image row order. Arrays stay private. A retained view is stable
after other chunks reuse builder scratch space or its cache entry is evicted.
Retaining many views keeps their memory live outside the cache's weight budget;
bounded consumers should release each after writing its fields.

`containsBlock` tests the chunk rectangle; `inBounds` also tests Earth coverage.
Invalid terrain and bed reads return `EarthGenConfig.MIN_Y - 1`. Existing public
scalar height methods retain their `MIN_TERRAIN_Y` fallback. Inland heads use
`MIN_Y` and kind `NONE` when inapplicable. Check validity and kind before treating
these numbers as observations. `terrainY` is the accepted height after spike
suppression and optional terrain fixes; despite the historical snapshot field
name `rawTerrainY`, it is not the decoded elevation source.

`waterDataComplete` retains the builder's decision for all required inputs in its
observation halo. A missing required seasonal-water tile disables inland analysis
for that snapshot while preserving valid fallback terrain. A present tile can
contain unknown pixels: the separate source availability and pixel-known flags
retain that uncertainty without changing refined values. Disabled inland water
has no required water inputs, so completeness is true and `inlandWaterEnabled`
is false. The production probe then defaults availability to true and known to
false; those defaults do not certify a water-tile read. Required elevation failure
still throws and does not produce a fallback snapshot.
The existing seasonal-water latitude coverage also applies: polar Earth corners
can have valid elevation and unavailable water support despite a working downloader.

`MappedWaterPolicy` shares the diagnostic surface arithmetic and generation's
inland-placement eligibility. Adapters supply sea level, dimension bounds and the
result of comparing the generator's stable Earth noise-settings key. Its primitive
methods preserve allocation-free scalar generation; nullable diagnostic methods
preserve existing null semantics and the source-reference policy version. Ocean
classification alone does not establish a wet band: a bed at sea level minus one
has no ocean water depth. A candidate height does not establish supported blocks,
carved openings, fluid behavior or cave connectivity.

Terrain fixes belong in the production sampling, refinement or water-analysis
code upstream of `TerrainChunkSnapshotBuilder`, with fixture tests. The builder
copies accepted results and source support into the snapshot. Shared arithmetic
belongs in `MappedWaterPolicy` when semantics match. Minecraft adapters retain
biome holders, noise contexts, collision checks, carvers, ticking and block writes.
Preview consumers should read this boundary instead of reimplementing algorithms
or using `EarthSamplingFacade.sampleTerrain` alone, which precedes refinement and
lake decisions. The public integration API remains unchanged.
