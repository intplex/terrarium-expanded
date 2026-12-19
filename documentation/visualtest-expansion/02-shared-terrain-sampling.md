# 02 · Shared terrain sampling

**Status** — Implemented. Independent of the server work. Read the [architecture and accessor guide](../visualtest/shared-terrain-sampling.md), [handoff index](README.md) and [field contract](contract.md). Verification is recorded below.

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

## Implementation verification · 2026-12-19

Implemented [TerrainChunkView](../../common/src/main/java/com/github/intplex/earth/terrain/TerrainChunkView.java) through `TerrainService.chunkViewAt`, backed directly by the existing cached snapshot. The view exposes validity before scalar height fallback, refined terrain/bed/water decisions, enabled/completeness state and separate source-water availability/known-pixel flags. Cache payload estimates increase from 4,992 to 5,058 bytes. Scalar reads use the same accessors; density, biome and voxel adapters retain their existing responsibilities. [MappedWaterPolicy](../../common/src/main/java/com/github/intplex/earth/terrain/MappedWaterPolicy.java) now supplies shared diagnostic arithmetic, inland eligibility and ocean-band arithmetic without changing source-reference policy v11 or null semantics. See the [architecture note](../visualtest/shared-terrain-sampling.md) for future terrain fixes and consumer usage.

Verified on Windows with Java 22.0.1, `visualTests=auto`, the supported Fabric 1.21.11 profile and `java.awt.headless=true`:

- `python scripts/visualtest/cli.py status --java-home C:/SSD-dev/java-jdk/jdk-22.0.1`: supported/enabled, server and client backends configured. Cache preparation took 4m33s.
- `gradlew.bat :common:test :fabric:test --no-problems-report --console=plain`: successful final invocation in 1m23s. Common: 651 tests, zero failures or skips. Fabric: 166 tests, zero failures, four existing skips; Fabric results were reused from the first full invocation, where they ran successfully. JUnit aggregate test time was 41.956s for common and 14.331s for Fabric.
- `gradlew.bat :common:test --tests com.github.intplex.earth.terrain.TerrainChunkViewTest --tests com.github.intplex.earth.terrain.MappedWaterPolicyTest --no-problems-report --console=plain`: all 24 cases passed in a fresh test JVM in 31s, with no Minecraft bootstrap, client or server startup.
- [View tests](../../common/src/test/java/com/github/intplex/earth/terrain/TerrainChunkViewTest.java) compare every column in each fixture chunk with scalar getters and the previous diagnostic arithmetic. Cases cover both terrain-fix modes, negative coordinates/corners, asymmetric eastward image rows, sea level, depthless ocean, lakes, disabled/missing/unknown water, missing halo inputs with known core pixels, suppressed water with a preserved bed, out-of-Earth validity and required-elevation failure/retry. Existing [golden coordinates](../../common/src/test/java/com/github/intplex/earth/terrain/TerrainServiceGoldenCoordinatesTest.java), [Arctic OSM recovery](../../common/src/test/java/com/github/intplex/earth/terrain/TerrainServiceBathymetryRecoveryTest.java) and [positive water interiors across seams](../../common/src/test/java/com/github/intplex/earth/terrain/TerrainServiceSurfaceWaterBehaviorTest.java) also check view parity.
- One cached build serves all fields for 256 columns. Retained views survive scratch reuse and cache clearing; weight eviction and the existing [concurrency](../../common/src/test/java/com/github/intplex/earth/terrain/TerrainServiceSnapshotConcurrencyTest.java), [eviction](../../common/src/test/java/com/github/intplex/earth/terrain/TerrainServiceCacheEvictionTest.java) and performance cases pass. Warmed scalar and view paths each measured **0 allocated bytes over 100,000 columns**, both in the full suite and isolated run.
- Review follow-up: `estimatedBytes()` uses named byte subtotals. The existing cache-weight/reuse and budget-eviction tests passed again in 33s; the estimated payload remains 5,058 bytes. The follow-up log is `cache-weight-refactor-tests.log` in the evidence directory below.
- [Policy tests](../../common/src/test/java/com/github/intplex/earth/terrain/MappedWaterPolicyTest.java) preserve 224 combinations of the previous diagnostic arithmetic, plus dimension bounds and generator eligibility. [Fabric diagnostic tests](../../fabric/src/test/java/com/github/intplex/visualtest/TerrainInvestigationEvidenceTest.java) preserve the policy version and nullable values. `git diff --check` passes.

Local logs, compatibility output, full-suite XML and the isolated results are retained under `documentation/visualtest/evidence/shared-terrain-sampling-20261219/`. Java used a workspace-local `java.io.tmpdir` because the initial mapping preparation could not use the default temporary location. The initial full run exposed two incorrect fixture expectations at polar coordinates outside the seasonal-water service's latitude coverage; corrected expectations retain all-column parity checks. Its failure log/XML remain intact. `--no-problems-report` avoids an access-denied overwrite of an existing Gradle HTML problems report; JUnit reports and checks remain enabled.

This change was tested without creating a world. Linux execution remains unmeasured; standalone preview launch and numeric output belong to plan 03.
