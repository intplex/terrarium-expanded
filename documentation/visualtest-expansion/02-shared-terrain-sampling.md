# 02 · Shared terrain sampling

**Status** — Proposed. Independent of the server work. Read the [handoff index](README.md) and [field contract](contract.md).

## Outcome

Give the preview the same answers as the mod by calling the **same compiled Java code**. Separate geographic inputs, refinement and mapped-water decisions from the Minecraft work of placing blocks. Preserve current world generation and avoid creating a second implementation of the terrain algorithms.

```mermaid
flowchart TD
    A[EarthSamplingFacade and tile services] --> B[TerrainChunkSnapshotBuilder]
    B --> C[Cached 16 by 16 snapshot]
    C --> D[Read-only column access]
    D --> E[Preview and numeric diagnostics]
    C --> F[Existing density and placement adapters]
    F --> G[Noise, carving and block placement]
    D --> H[Mapped water policy]
    H --> E
    H --> F
```

## Implementation

1. Characterize [TerrainService](../../common/src/main/java/com/github/intplex/earth/terrain/TerrainService.java) and [TerrainChunkSnapshotBuilder](../../common/src/main/java/com/github/intplex/earth/terrain/TerrainChunkSnapshotBuilder.java) with the existing [golden-coordinate fixtures](../../common/src/test/java/com/github/intplex/earth/terrain/TerrainServiceGoldenCoordinatesTest.java). Trace the actual callers before moving logic. Keep `EarthSamplingFacade.sampleTerrain` as an upstream input. By itself it misses spike suppression, inland analysis and lake decisions.
2. In `common` add a narrow internal read-only view over a single cached [snapshot](../../common/src/main/java/com/github/intplex/earth/terrain/TerrainChunkSnapshot.java). Obtain it through the existing `snapshotFor` path once per touched 16×16 area. Expose typed reads or a visitor over a clipped rectangle using primitives and existing enums. Keep arrays private and results independent of thread-local scratch storage. Do not require `Level`, `ChunkAccess`, server, client, renderer or test classes at this boundary. Existing Minecraft adapters may still depend on those classes.
3. Expose in-bounds state before public height fallback. Carry the builder's `waterDataComplete` alongside the results, distinguishing inland water disabled from a fallback. Update cache weight estimates if necessary. Preserve separate raw-source uncertainty and refined values. The snapshot uses X-major local indexing while image rows run east along X. Test the conversion on an asymmetric fixture.
4. Extract pure shared predicates where semantics match. In particular, share the arithmetic from [TerrainInvestigationEvidence.mappedWaterSurface](../../fabric/src/gametest/java/com/github/intplex/visualtest/TerrainInvestigationEvidence.java) and the eligibility condition in [InlandWaterChunkPostProcessor.shouldProcess](../../common/src/main/java/com/github/intplex/earth/terrain/InlandWaterChunkPostProcessor.java). Supply sea level, dimension bounds and stable Earth noise-settings identity from adapters. Keep ocean classification distinct from a wet band. Preserve the existing diagnostic policy version and null semantics. Never infer bed support or cave connectivity here.
5. Keep generation's existing scalar hot paths allocation-free. Route common reads through the same accessors. Keep biome holders, noise contexts, collision tests, carvers, ticking and voxel writes in their respective Minecraft adapters. Leave the public integration API unchanged. Add a short architectural note documenting where a future terrain fix belongs.

## Acceptance

- Compare view fields against existing scalar getters and diagnostic reference arithmetic at every valid fixture coordinate, including negative X/Z, chunk corners, sea level, an ocean with no water depth, a lake and an out-of-range position.
- Cover both terrain-fix modes, missing seasonal water, suppressed water with a preserved bed, OSM coast recovery and an unavailable required tile. Confirm generation still follows its original failure policy.
- Run `:common:test` and the affected `:fabric:test` cases, including [snapshot concurrency](../../common/src/test/java/com/github/intplex/earth/terrain/TerrainServiceSnapshotConcurrencyTest.java) and [cache eviction](../../common/src/test/java/com/github/intplex/earth/terrain/TerrainServiceCacheEvictionTest.java). Compare build counts and allocation behaviour against the old path. Assert one cached snapshot can serve every requested plane.
- Supply a small test using the accessor directly without Minecraft startup. No CLI, file format writer or image processing belongs in this change.
