package com.github.intplex.earth.terrain;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotSame;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assumptions.assumeTrue;

import com.github.intplex.earth.EarthGenConfig;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;

import java.awt.image.BufferedImage;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.lang.management.ManagementFactory;
import java.net.URI;
import java.nio.file.Path;
import java.util.HashMap;
import java.util.Map;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.function.IntBinaryOperator;

import javax.imageio.ImageIO;

/** Exercises the production accessor with synthetic tile services and no Minecraft startup. */
class TerrainChunkViewTest {
    private static final int WET = 0xFF0000AA;
    private static final int DRY = 0xFFFFFFFF;
    private static final int UNKNOWN = 0xFFCCCCCC;
    private static volatile long allocationChecksum;
    @TempDir Path tempDir;
    private int installations;

    @AfterEach
    void resetServices() {
        TerrainServices.resetForTesting();
    }

    @ParameterizedTest
    @ValueSource(booleans = {false, true})
    void everyColumnUsesTheSameCachedProductionAnswersAtNegativeCoordinatesAndCorners(
            boolean terrainFixes) throws Exception {
        install((x, z) -> 80 + Math.floorMod(x, 32) + 2 * Math.floorMod(z, 32), (x, z) -> DRY);
        configure(terrainFixes, true, false, false);
        int edge = EarthGenConfig.halfSpan() - 1;
        for (int[] point :
                new int[][] {
                    {-17, -1}, {-1, -16}, {0, 0}, {15, 15}, {16, -32}, {edge, edge}, {-edge, -edge}
                }) {
            TerrainChunkView view = TerrainService.chunkViewAt(point[0], point[1]);
            assertEquals(Math.floorDiv(point[0], 16) * 16, view.chunkMinX());
            assertEquals(Math.floorDiv(point[1], 16) * 16, view.chunkMinZ());
            assertSame(TerrainService.snapshotIdentityForTesting(point[0], point[1]), view);
            boolean polarCorner = Math.abs(point[1]) == edge;
            assertEquals(
                    !polarCorner,
                    view.waterDataComplete(),
                    "Polar Earth corners remain outside the seasonal-water service's latitude coverage");
            assertEquals(!polarCorner, view.sourceWaterDataAvailableAt(point[0], point[1]));
            assertEquals(!polarCorner, view.sourceWaterPixelKnownAt(point[0], point[1]));
            assertTrue(view.inlandWaterEnabled());
            assertPlaneParity(view);
            assertSame(
                    view, TerrainService.chunkViewAt(view.chunkMinX() + 15, view.chunkMinZ() + 15));
        }
    }

    @Test
    void asymmetricSnapshotConvertsToEastwardImageRowsAndCanBeClipped() throws Exception {
        install((x, z) -> 80 + Math.floorMod(x, 32) + 2 * Math.floorMod(z, 32), (x, z) -> DRY);
        TerrainChunkView view = TerrainService.chunkViewAt(-1, 0);
        int[] rows = terrainRows(view, -13, 3, -5, 11);
        for (int row = 0; row < 8; row++) {
            for (int column = 0; column < 8; column++) {
                assertEquals(80 + 19 + column + 2 * (3 + row), rows[row * 8 + column]);
            }
        }
        assertEquals(1, rows[1] - rows[0], "Image columns advance east along X");
        assertEquals(2, rows[8] - rows[0], "Image rows advance south along Z");
    }

    @Test
    void retainedViewIsIndependentOfScratchReuseAndCacheEviction() throws Exception {
        install((x, z) -> 80 + Math.floorMod(x, 32) + 2 * Math.floorMod(z, 32), (x, z) -> DRY);
        TerrainChunkView retained = TerrainService.chunkViewAt(-1, 0);
        int[] before = terrainRows(retained, -16, 0, 0, 16);
        TerrainService.chunkViewAt(64, 32);
        TerrainService.chunkViewAt(128, 64);
        TerrainService.clearCaches();
        TerrainChunkView rebuilt = TerrainService.chunkViewAt(-1, 0);
        assertNotSame(retained, rebuilt);
        assertArrayEquals(before, terrainRows(retained, -16, 0, 0, 16));
        assertArrayEquals(before, terrainRows(rebuilt, -16, 0, 0, 16));
    }

    @Test
    void oceanClassificationIsIndependentOfWhetherAWaterBandExists() throws Exception {
        installMeters(key -> flatTerrainPng(0), key -> waterPng(key, (x, z) -> DRY));
        TerrainChunkView noDepth = TerrainService.chunkViewAt(0, 0);
        assertTrue(noDepth.oceanAt(0, 0));
        assertEquals(EarthGenConfig.activeSeaLevel() - 1, noDepth.effectiveSolidTopY(0, 0));
        assertEquals(MappedWaterPolicy.NO_SURFACE_WATER, mappedSurface(noDepth, 0, 0));
        assertPlaneParity(noDepth);

        install((x, z) -> 30, (x, z) -> DRY);
        TerrainChunkView ocean = TerrainService.chunkViewAt(-1, -1);
        assertTrue(ocean.oceanAt(-1, -1));
        assertEquals(EarthGenConfig.activeSeaLevel() - 1, mappedSurface(ocean, -1, -1));
        assertPlaneParity(ocean);

        install((x, z) -> 63, (x, z) -> DRY);
        TerrainChunkView land = TerrainService.chunkViewAt(0, 0);
        assertFalse(land.oceanAt(0, 0));
        assertEquals(63, land.terrainY(0, 0));
        assertEquals(MappedWaterPolicy.NO_SURFACE_WATER, mappedSurface(land, 0, 0));
        assertPlaneParity(land);
    }

    @ParameterizedTest
    @ValueSource(booleans = {false, true})
    void completeLakeExposesRefinedHeadBedAndInteriorFromOneSnapshot(boolean terrainFixes)
            throws Exception {
        install(
                (x, z) -> inLake(x, z) ? (x < 0 ? 63 : 64) : 75,
                (x, z) -> inLake(x, z) ? WET : DRY);
        configure(terrainFixes, true, false, false);
        TerrainChunkView view = TerrainService.chunkViewAt(-1, 0);
        assertEquals(WaterBodyKind.LAKE, view.waterBodyKind(-1, 0));
        assertFalse(view.oceanAt(-1, 0));
        assertFalse(view.inlandWaterInteriorAt(-1, 0));
        assertTrue(view.effectiveSolidTopY(-1, 0) < view.inlandWaterSurfaceY(-1, 0));
        assertPlaneParity(view);
    }

    @Test
    void missingSeasonalityAndDisabledWaterRemainDistinctFromObservedDryData() throws Exception {
        AtomicInteger waterFetches = new AtomicInteger();
        installMeters(
                key -> flatTerrainPng(350),
                key -> {
                    waterFetches.incrementAndGet();
                    throw new RemotePngTileStore.HttpStatusException(
                            404, URI.create("https://example.invalid/water.png"));
                });
        TerrainChunkView missing = TerrainService.chunkViewAt(0, 0);
        assertTrue(missing.inlandWaterEnabled());
        assertFalse(missing.waterDataComplete());
        assertFalse(missing.sourceWaterDataAvailableAt(0, 0));
        assertFalse(missing.sourceWaterPixelKnownAt(0, 0));
        assertEquals(WaterBodyKind.NONE, missing.waterBodyKind(0, 0));
        assertPlaneParity(missing);
        int attemptedFetches = waterFetches.get();

        configure(false, false, false, false);
        TerrainChunkView disabled = TerrainService.chunkViewAt(0, 0);
        assertFalse(disabled.inlandWaterEnabled());
        assertTrue(
                disabled.waterDataComplete(),
                "No seasonal water inputs are required when inland water is disabled");
        assertTrue(
                disabled.sourceWaterDataAvailableAt(0, 0),
                "The disabled production probe uses availability's true default");
        assertFalse(disabled.sourceWaterPixelKnownAt(0, 0));
        assertPlaneParity(disabled);
        assertEquals(attemptedFetches, waterFetches.get());

        install((x, z) -> 70, (x, z) -> DRY);
        TerrainChunkView dry = TerrainService.chunkViewAt(0, 0);
        assertTrue(dry.inlandWaterEnabled());
        assertTrue(dry.waterDataComplete());
        assertTrue(dry.sourceWaterDataAvailableAt(0, 0));
        assertTrue(dry.sourceWaterPixelKnownAt(0, 0));
        assertEquals(WaterBodyKind.NONE, dry.waterBodyKind(0, 0));
    }

    @Test
    void missingWaterOnlyInTheObservationHaloDegradesTheSnapshotDespiteKnownWetCorePixels()
            throws Exception {
        TileKey missingWestTile = new TileKey(127, 128);
        installMeters(
                key -> flatTerrainPng(350),
                key -> {
                    if (key.equals(missingWestTile)) {
                        throw new RemotePngTileStore.HttpStatusException(
                                404, URI.create("https://example.invalid/west-water.png"));
                    }
                    return waterPng(key, (x, z) -> WET);
                });
        TerrainChunkView view = TerrainService.chunkViewAt(0, 0);
        assertTrue(view.inlandWaterEnabled());
        assertTrue(view.inBounds(0, 0));
        assertTrue(view.sourceWaterDataAvailableAt(0, 0));
        assertTrue(view.sourceWaterPixelKnownAt(0, 0));
        assertFalse(
                view.waterDataComplete(),
                "Missing required halo data disables inland analysis for the entire snapshot");
        assertEquals(EarthGenConfig.mapMetersToTerrainY(350), view.terrainY(0, 0));
        assertEquals(view.terrainY(0, 0), view.effectiveSolidTopY(0, 0));
        assertEquals(WaterBodyKind.NONE, view.waterBodyKind(0, 0));
        assertEquals(EarthGenConfig.MIN_Y, view.inlandWaterSurfaceY(0, 0));
        assertFalse(view.inlandWaterInteriorAt(0, 0));
    }

    @Test
    void downloadedUnknownPixelsRetainUncertaintyAlongsideValidTerrain() throws Exception {
        install((x, z) -> 70, (x, z) -> x == 0 && z == 0 ? UNKNOWN : DRY);
        TerrainChunkView view = TerrainService.chunkViewAt(0, 0);
        assertTrue(
                view.waterDataComplete(),
                "Available tiles do not certify that every pixel is known");
        assertTrue(view.sourceWaterDataAvailableAt(0, 0));
        assertFalse(view.sourceWaterPixelKnownAt(0, 0));
        assertTrue(view.sourceWaterPixelKnownAt(1, 0));
        assertEquals(70, view.terrainY(0, 0));
        assertEquals(WaterBodyKind.NONE, view.waterBodyKind(0, 0));
        assertPlaneParity(view);
    }

    @Test
    void suppressedWaterRetainsItsMappedBedWithoutInventingAMappedSurface() throws Exception {
        install((x, z) -> 63, (x, z) -> x == 20 && z == 20 ? WET : DRY);
        TerrainChunkView original = TerrainService.chunkViewAt(20, 20);
        assertEquals(WaterBodyKind.RIVER, original.waterBodyKind(20, 20));
        int preservedBed = original.effectiveSolidTopY(20, 20);
        configure(false, true, true, false);
        TerrainChunkView suppressed = TerrainService.chunkViewAt(20, 20);
        assertEquals(WaterBodyKind.NONE, suppressed.waterBodyKind(20, 20));
        assertEquals(EarthGenConfig.MIN_Y, suppressed.inlandWaterSurfaceY(20, 20));
        assertEquals(preservedBed, suppressed.effectiveSolidTopY(20, 20));
        assertEquals(MappedWaterPolicy.NO_SURFACE_WATER, mappedSurface(suppressed, 20, 20));
        assertPlaneParity(suppressed);
    }

    @Test
    void outOfEarthStateIsVisibleBeforeThePublicHeightFallback() throws Exception {
        AtomicInteger downloads = new AtomicInteger();
        installMeters(
                key -> {
                    downloads.incrementAndGet();
                    return flatTerrainPng(350);
                },
                key -> {
                    downloads.incrementAndGet();
                    return waterPng(key, (x, z) -> DRY);
                });
        int x = EarthGenConfig.halfSpan();
        TerrainChunkView view = TerrainService.chunkViewAt(x, 0);
        assertTrue(
                view.containsBlock(x, 0),
                "Chunk membership does not imply projected Earth coverage");
        assertFalse(view.inBounds(x, 0));
        assertFalse(view.containsBlock(x - 1, 0));
        assertEquals(EarthGenConfig.MIN_Y - 1, view.terrainY(x, 0));
        assertEquals(EarthGenConfig.MIN_Y - 1, view.effectiveSolidTopY(x, 0));
        assertEquals(EarthGenConfig.MIN_TERRAIN_Y, TerrainService.terrainYAtXZ(x, 0));
        assertEquals(EarthGenConfig.MIN_TERRAIN_Y, TerrainService.effectiveSolidTopYAtXZ(x, 0));
        assertEquals(WaterBodyKind.NONE, view.waterBodyKind(x, 0));
        assertEquals(MappedWaterPolicy.NO_SURFACE_WATER, view.mappedInlandWaterY(x, 0));
        assertEquals(MappedWaterPolicy.NO_SURFACE_WATER, view.mappedInlandWaterY(x - 1, 0));
        assertFalse(view.oceanAt(x, 0));
        assertFalse(view.sourceWaterDataAvailableAt(x, 0));
        assertFalse(view.sourceWaterPixelKnownAt(x, 0));
        assertPlaneParity(view);
        // The builder's westward halo may touch valid columns; accessor reads themselves do not
        // fetch.
        int builtDownloads = downloads.get();
        view.terrainY(x, 0);
        view.inlandWaterSurfaceY(x, 0);
        assertEquals(builtDownloads, downloads.get());
    }

    @Test
    void unavailableRequiredElevationFailsForTheViewAndScalarAndCanRetry() throws Exception {
        AtomicBoolean unavailable = new AtomicBoolean(true);
        byte[] valid = flatTerrainPng(350);
        installMeters(
                key -> {
                    if (unavailable.get()) {
                        throw new IOException("synthetic required elevation outage");
                    }
                    return valid;
                },
                key -> waterPng(key, (x, z) -> DRY));
        assertThrows(TileUnavailableException.class, () -> TerrainService.chunkViewAt(0, 0));
        assertThrows(TileUnavailableException.class, () -> TerrainService.terrainYAtXZ(0, 0));
        unavailable.set(false);
        TerrainChunkView recovered = TerrainService.chunkViewAt(0, 0);
        assertTrue(recovered.inBounds(0, 0));
        assertPlaneParity(recovered);
    }

    @Test
    void allRequestedPlanesRequireOnlyOneCacheBuild() throws Exception {
        install((x, z) -> 70, (x, z) -> DRY);
        TerrainChunkSnapshot snapshot = (TerrainChunkSnapshot) TerrainService.chunkViewAt(-1, -1);
        TerrainService.ChunkSnapshotCache cache =
                new TerrainService.ChunkSnapshotCache(1024 * 1024, 0);
        AtomicInteger builds = new AtomicInteger();
        TerrainService.ChunkSnapshotBuilder builder =
                (x, z) -> {
                    builds.incrementAndGet();
                    return snapshot;
                };
        for (int z = -16; z < 0; z++) {
            for (int x = -16; x < 0; x++) {
                TerrainChunkView view = cache.getOrBuildFor(x, z, builder);
                assertSame(snapshot, view);
                assertEquals(70, view.terrainY(x, z));
                assertEquals(70, view.effectiveSolidTopY(x, z));
                assertFalse(view.oceanAt(x, z));
                assertFalse(view.inlandWaterInteriorAt(x, z));
                assertEquals(WaterBodyKind.NONE, view.waterBodyKind(x, z));
                assertEquals(EarthGenConfig.MIN_Y, view.inlandWaterSurfaceY(x, z));
                assertTrue(view.sourceWaterDataAvailableAt(x, z));
                assertTrue(view.sourceWaterPixelKnownAt(x, z));
                assertTrue(view.waterDataComplete());
            }
        }
        assertEquals(1, builds.get());
        assertEquals(
                4_992 + 2 * 4 * Long.BYTES + 2 * Byte.BYTES,
                snapshot.estimatedBytes(),
                "Cache weight includes the two source-support bitsets and water-state flags");
        assertEquals(snapshot.estimatedBytes(), cache.currentWeightBytes());
    }

    @Test
    void addedSourceSupportStateParticipatesInCacheBudgetEviction() throws Exception {
        install((x, z) -> 70, (x, z) -> DRY);
        TerrainChunkSnapshot first = (TerrainChunkSnapshot) TerrainService.chunkViewAt(0, 0);
        TerrainChunkSnapshot second = (TerrainChunkSnapshot) TerrainService.chunkViewAt(16, 0);
        TerrainService.ChunkSnapshotCache cache =
                new TerrainService.ChunkSnapshotCache(first.estimatedBytes(), 0);
        AtomicInteger builds = new AtomicInteger();
        TerrainService.ChunkSnapshotBuilder builder =
                (x, z) -> {
                    builds.incrementAndGet();
                    return x == 0 ? first : second;
                };
        assertSame(first, cache.getOrBuildFor(0, 0, builder));
        assertSame(second, cache.getOrBuildFor(16, 0, builder));
        assertEquals(first.estimatedBytes(), cache.currentWeightBytes());
        assertSame(first, cache.getOrBuildFor(0, 0, builder));
        assertEquals(
                3,
                builds.get(),
                "A one-snapshot budget must evict the older view including its source-support state");
    }

    @Test
    void retainedViewAndExistingScalarReadsStayAllocationFreeAfterWarmup() throws Exception {
        var platformBean = ManagementFactory.getThreadMXBean();
        assumeTrue(
                platformBean instanceof com.sun.management.ThreadMXBean,
                "This JVM does not expose per-thread allocation measurements");
        var allocations = (com.sun.management.ThreadMXBean) platformBean;
        assumeTrue(allocations.isThreadAllocatedMemorySupported());
        if (!allocations.isThreadAllocatedMemoryEnabled()) {
            allocations.setThreadAllocatedMemoryEnabled(true);
        }
        install((x, z) -> 70, (x, z) -> DRY);
        TerrainChunkView view = TerrainService.chunkViewAt(-1, 0);
        assertSame(
                view,
                TerrainService.chunkViewAt(-16, 15),
                "Acquisition returns the cached snapshot without a wrapper");
        long threadId = Thread.currentThread().threadId();
        int columns = 100_000;
        allocationChecksum = scalarChecksum(columns) ^ viewChecksum(view, columns);
        for (int warm = 0; warm < 1_000; warm++) {
            allocations.getThreadAllocatedBytes(threadId);
        }

        long scalarBytes = Long.MAX_VALUE;
        long viewBytes = Long.MAX_VALUE;
        for (int trial = 0; trial < 3; trial++) {
            long scalarStart = allocations.getThreadAllocatedBytes(threadId);
            long scalarResult = scalarChecksum(columns);
            long scalarEnd = allocations.getThreadAllocatedBytes(threadId);
            long viewStart = allocations.getThreadAllocatedBytes(threadId);
            long viewResult = viewChecksum(view, columns);
            long viewEnd = allocations.getThreadAllocatedBytes(threadId);
            allocationChecksum ^= scalarResult ^ viewResult;
            scalarBytes = Math.min(scalarBytes, scalarEnd - scalarStart);
            viewBytes = Math.min(viewBytes, viewEnd - viewStart);
        }
        assertTrue(
                scalarBytes <= 1024,
                "Warm scalar reads allocated "
                        + scalarBytes
                        + " bytes for "
                        + columns
                        + " columns");
        assertTrue(
                viewBytes <= 1024,
                "Warm view reads allocated " + viewBytes + " bytes for " + columns + " columns");
        System.out.println(
                "Warm terrain reads: columns="
                        + columns
                        + ", scalarAllocatedBytes="
                        + scalarBytes
                        + ", viewAllocatedBytes="
                        + viewBytes);
    }

    private static long scalarChecksum(int columns) {
        long result = 0;
        for (int i = 0; i < columns; i++) {
            int x = -16 + (i & 15);
            int z = (i >>> 4) & 15;
            int terrain = TerrainService.terrainYAtXZ(x, z);
            int solid = TerrainService.effectiveSolidTopYAtXZ(x, z);
            boolean ocean = TerrainService.isOceanAtXZ(x, z);
            boolean interior = TerrainService.isInlandWaterInteriorAtXZ(x, z);
            int inland = TerrainService.inlandWaterSurfaceYAtXZ(x, z);
            WaterBodyKind kind = TerrainService.inlandWaterKindAtXZ(x, z);
            int surface =
                    MappedWaterPolicy.mappedWaterSurfaceY(
                            solid, 63, ocean, kind != WaterBodyKind.NONE, inland);
            result +=
                    terrain
                            + solid
                            + inland
                            + kind.ordinal()
                            + (ocean ? 1 : 0)
                            + (interior ? 1 : 0)
                            + surface;
        }
        return result;
    }

    private static long viewChecksum(TerrainChunkView view, int columns) {
        long result = 0;
        for (int i = 0; i < columns; i++) {
            int x = -16 + (i & 15);
            int z = (i >>> 4) & 15;
            int terrain = view.terrainY(x, z);
            int solid = view.effectiveSolidTopY(x, z);
            boolean ocean = view.oceanAt(x, z);
            boolean interior = view.inlandWaterInteriorAt(x, z);
            int inland = view.inlandWaterSurfaceY(x, z);
            WaterBodyKind kind = view.waterBodyKind(x, z);
            int surface =
                    MappedWaterPolicy.mappedWaterSurfaceY(
                            solid, 63, ocean, kind != WaterBodyKind.NONE, inland);
            result +=
                    terrain
                            + solid
                            + inland
                            + kind.ordinal()
                            + (ocean ? 1 : 0)
                            + (interior ? 1 : 0)
                            + surface;
            result +=
                    (view.inBounds(x, z) ? 1 : 0)
                            + (view.inlandWaterEnabled() ? 1 : 0)
                            + (view.waterDataComplete() ? 1 : 0)
                            + (view.sourceWaterDataAvailableAt(x, z) ? 1 : 0)
                            + (view.sourceWaterPixelKnownAt(x, z) ? 1 : 0);
        }
        return result;
    }

    static void assertPlaneParity(TerrainChunkView view) {
        EarthSamplingFacade.LocalTileCaches sourceCaches =
                EarthSamplingFacade.LocalTileCaches.hotPathCaches();
        for (int z = view.chunkMinZ(); z < view.chunkMinZ() + 16; z++) {
            for (int x = view.chunkMinX(); x < view.chunkMinX() + 16; x++) {
                assertTrue(view.containsBlock(x, z));
                int terrain =
                        view.inBounds(x, z) ? view.terrainY(x, z) : EarthGenConfig.MIN_TERRAIN_Y;
                int solid =
                        view.inBounds(x, z)
                                ? view.effectiveSolidTopY(x, z)
                                : EarthGenConfig.MIN_TERRAIN_Y;
                assertEquals(TerrainService.terrainYAtXZ(x, z), terrain);
                assertEquals(TerrainService.effectiveSolidTopYAtXZ(x, z), solid);
                assertEquals(TerrainService.isOceanAtXZ(x, z), view.oceanAt(x, z));
                assertEquals(
                        TerrainService.isInlandWaterInteriorAtXZ(x, z),
                        view.inlandWaterInteriorAt(x, z));
                assertEquals(TerrainService.inlandWaterKindAtXZ(x, z), view.waterBodyKind(x, z));
                assertEquals(
                        TerrainService.inlandWaterSurfaceYAtXZ(x, z),
                        view.inlandWaterSurfaceY(x, z));
                var source = EarthSamplingFacade.sampleTerrain(x, z, sourceCaches);
                assertEquals(source.inBounds(), view.inBounds(x, z));
                if (view.inBounds(x, z) && view.inlandWaterEnabled()) {
                    assertEquals(
                            source.surfaceWaterDataAvailable(),
                            view.sourceWaterDataAvailableAt(x, z));
                    assertEquals(
                            source.surfaceWaterPixelKnown(), view.sourceWaterPixelKnownAt(x, z));
                }
                boolean hasInlandWater =
                        TerrainService.inlandWaterKindAtXZ(x, z) != WaterBodyKind.NONE;
                int expectedHead =
                        hasInlandWater
                                ? TerrainService.inlandWaterSurfaceYAtXZ(x, z)
                                : MappedWaterPolicy.NO_SURFACE_WATER;
                assertEquals(
                        expectedHead,
                        view.mappedInlandWaterY(x, z),
                        "Original generation lookup must agree with the view");
                // Original TerrainInvestigationEvidence arithmetic, independently retained as the
                // reference.
                Integer expectedSurface =
                        view.oceanAt(x, z) && solid < EarthGenConfig.activeSeaLevel() - 1
                                ? EarthGenConfig.activeSeaLevel() - 1
                                : null;
                if (hasInlandWater) {
                    int inlandY = view.inlandWaterSurfaceY(x, z);
                    expectedSurface =
                            expectedSurface == null ? inlandY : Math.max(expectedSurface, inlandY);
                }
                assertEquals(
                        expectedSurface == null
                                ? MappedWaterPolicy.NO_SURFACE_WATER
                                : expectedSurface,
                        mappedSurface(view, x, z));
            }
        }
    }

    private static int mappedSurface(TerrainChunkView view, int x, int z) {
        int inland = view.mappedInlandWaterY(x, z);
        return MappedWaterPolicy.mappedWaterSurfaceY(
                view.effectiveSolidTopY(x, z),
                EarthGenConfig.activeSeaLevel(),
                view.oceanAt(x, z),
                inland != MappedWaterPolicy.NO_SURFACE_WATER,
                inland);
    }

    private static int[] terrainRows(
            TerrainChunkView view, int minX, int minZ, int maxX, int maxZ) {
        int width = maxX - minX;
        int[] rows = new int[width * (maxZ - minZ)];
        for (int z = minZ; z < maxZ; z++) {
            for (int x = minX; x < maxX; x++) {
                rows[(z - minZ) * width + x - minX] = view.terrainY(x, z);
            }
        }
        return rows;
    }

    private static boolean inLake(int x, int z) {
        return Math.abs(x) <= 12 && Math.abs(z) <= 12;
    }

    private void install(IntBinaryOperator heights, IntBinaryOperator waterColors)
            throws Exception {
        installMeters(key -> terrainPng(key, heights), key -> waterPng(key, waterColors));
    }

    private void installMeters(
            TerrariumTileService.TileDownloader terrainDownloader,
            SurfaceWaterTileService.TileDownloader waterDownloader) {
        TerrainServices.resetForTesting();
        TerrainServices.syncEarthProfile(new EarthGenerationProfile(8, 256, 0, 63));
        Path directory = tempDir.resolve("fixture-" + installations++);
        TerrariumTileService terrain =
                TerrariumTileService.forTesting(
                        new TerrariumTileService.Config(
                                directory.resolve("terrain"),
                                Executors.newSingleThreadExecutor(),
                                terrainDownloader,
                                64,
                                0,
                                8));
        SurfaceWaterTileService water =
                SurfaceWaterTileService.forTesting(
                        new SurfaceWaterTileService.Config(
                                directory.resolve("water"),
                                Executors.newSingleThreadExecutor(),
                                waterDownloader,
                                64,
                                0,
                                8));
        TerrainServices.overrideServicesForTesting(terrain, null, null, water);
        configure(false, true, false, false);
    }

    private static void configure(
            boolean terrain, boolean enabled, boolean suppression, boolean infill) {
        EarthGenerationProfile p = TerrainServices.requireContext().profile();
        TerrainServices.syncEarthProfile(
                new EarthGenerationProfile(
                        p.zoom(),
                        p.maxMountainY(),
                        p.oceanFloorY(),
                        p.seaLevel(),
                        p.belowSeaHeightMode(),
                        p.aboveSeaHeightMode(),
                        p.terrainBaseUrl(),
                        p.biomesBaseUrl(),
                        p.surfaceWaterBaseUrl(),
                        terrain
                                ? EarthGenerationProfile.TERRAIN_FIXES_ISOLATED_COLUMNS
                                : EarthGenerationProfile.TERRAIN_FIXES_NONE,
                        p.worldgenToggles(),
                        p.worldBorder(),
                        p.spawnLatitude(),
                        p.spawnLongitude(),
                        new InlandWaterSettings(enabled, 10, suppression, infill)));
    }

    private static byte[] terrainPng(TileKey key, IntBinaryOperator heights) throws IOException {
        Map<Integer, Integer> colors = new HashMap<>();
        return png(
                key,
                (x, z) ->
                        colors.computeIfAbsent(
                                heights.applyAsInt(x, z), y -> encodeMeters(metersForHeight(y))),
                BufferedImage.TYPE_INT_RGB);
    }

    private static byte[] flatTerrainPng(double meters) throws IOException {
        int color = encodeMeters(meters);
        return png(new TileKey(0, 0), (x, z) -> color, BufferedImage.TYPE_INT_RGB);
    }

    private static byte[] waterPng(TileKey key, IntBinaryOperator colors) throws IOException {
        return png(key, colors, BufferedImage.TYPE_INT_ARGB);
    }

    private static byte[] png(TileKey key, IntBinaryOperator colors, int type) throws IOException {
        BufferedImage image = new BufferedImage(256, 256, type);
        int half = EarthGenConfig.halfSpanForZoom(8);
        for (int x = 0; x < 256; x++) {
            for (int z = 0; z < 256; z++) {
                image.setRGB(
                        x,
                        z,
                        colors.applyAsInt(key.x() * 256 + x - half, key.y() * 256 + z - half));
            }
        }
        ByteArrayOutputStream output = new ByteArrayOutputStream();
        assertTrue(ImageIO.write(image, "png", output));
        return output.toByteArray();
    }

    private static double metersForHeight(int y) {
        int step = y < EarthGenConfig.activeSeaLevel() - 1 ? -1 : 1;
        for (int meters = step; Math.abs(meters) <= 32768; meters += step) {
            if (EarthGenConfig.mapMetersToTerrainY(meters) == y) {
                return meters;
            }
        }
        throw new AssertionError("No synthetic source elevation maps to Y=" + y);
    }

    private static int encodeMeters(double meters) {
        double shifted = meters + 32768;
        int red = (int) Math.floor(shifted / 256);
        int green = (int) Math.floor(shifted - red * 256);
        int blue = (int) Math.round((shifted - red * 256 - green) * 256);
        return red << 16 | green << 8 | blue;
    }
}
