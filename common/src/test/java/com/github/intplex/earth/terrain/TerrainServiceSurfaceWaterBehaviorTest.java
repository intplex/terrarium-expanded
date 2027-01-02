package com.github.intplex.earth.terrain;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.github.intplex.earth.EarthGenConfig;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;

import java.awt.image.BufferedImage;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.net.URI;
import java.nio.file.Path;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.function.IntBinaryOperator;

import javax.imageio.ImageIO;

class TerrainServiceSurfaceWaterBehaviorTest {
    @TempDir Path tempDir;

    @AfterEach
    void tearDown() {
        TerrainServices.resetForTesting();
    }

    @Test
    void outOfCoverageChunksSkipSurfaceWaterFetches() throws Exception {
        AtomicInteger waterFetches = new AtomicInteger();
        installServices(
                key -> createTerrariumPngForMeters(250.0),
                key -> {
                    waterFetches.incrementAndGet();
                    return createSurfaceWaterPng(0xFF0000AA);
                });

        EarthGenConfig.BlockCoordinates target =
                EarthGenConfig.geoToBlock(-70.0, 0.0)
                        .orElseThrow(() ->
                                new IllegalStateException(
                                        "Expected -70 latitude to be projectable"));

        TerrainService.clearCaches();
        WaterBodyKind kind = TerrainService.inlandWaterKindAtXZ(target.x(), target.z());

        assertEquals(WaterBodyKind.NONE, kind);
        assertEquals(
                0,
                waterFetches.get(),
                "Surface-water downloader should not be called outside configured coverage");
    }

    @Test
    void missingSurfaceWaterTileSkipsInlandAnalysisForEntireChunkSnapshot() throws Exception {
        AtomicInteger missingTileFetches = new AtomicInteger();
        TileKey missingTile = new TileKey(127, 127);

        installServices(
                key -> createTerrariumPngForMeters(250.0),
                key -> {
                    if (key.equals(missingTile)) {
                        missingTileFetches.incrementAndGet();
                        throw new RemotePngTileStore.HttpStatusException(
                                404,
                                URI.create(
                                        "https://example.invalid/"
                                                + key.x()
                                                + "/"
                                                + key.y()
                                                + ".png"));
                    }
                    return createSurfaceWaterPng(0xFF0000AA);
                });

        TerrainService.clearCaches();
        WaterBodyKind center = TerrainService.inlandWaterKindAtXZ(0, 0);
        WaterBodyKind nearby = TerrainService.inlandWaterKindAtXZ(8, 8);

        assertEquals(
                WaterBodyKind.NONE,
                center,
                "Missing sampled surface-water tile should disable inland water for the chunk snapshot");
        assertEquals(WaterBodyKind.NONE, nearby);
        assertFalse(TerrainService.isInlandWaterInteriorAtXZ(0, 0));
        assertEquals(
                1,
                missingTileFetches.get(),
                "Missing tile should be attempted once for the chunk snapshot");
    }

    @ParameterizedTest
    @ValueSource(booleans = {false, true})
    void failedSurfaceWaterTileAbortsSnapshotAndCanRetryWithoutClearingCaches(boolean corruptPng)
            throws Exception {
        AtomicInteger failedTileFetches = new AtomicInteger();
        AtomicBoolean unavailable = new AtomicBoolean(true);
        TileKey failedTile = new TileKey(127, 127);

        installServices(
                key -> createTerrariumPngForMeters(250.0),
                key -> {
                    if (key.equals(failedTile) && unavailable.get()) {
                        failedTileFetches.incrementAndGet();
                        if (corruptPng) {
                            return new byte[] {0, 1, 2};
                        }
                        throw new IOException("Synthetic network failure");
                    }
                    return createSurfaceWaterPng(0xFF0000AA);
                });

        TerrainService.clearCaches();
        assertThrows(
                TileUnavailableException.class, () -> TerrainService.inlandWaterKindAtXZ(0, 0));
        assertThrows(
                TileUnavailableException.class, () -> TerrainService.inlandWaterKindAtXZ(0, 0));
        assertEquals(
                2,
                failedTileFetches.get(),
                "Failed lookups must not be retained in the local tile cache");
        unavailable.set(false);
        TerrainService.snapshotIdentityForTesting(0, 0);
        assertEquals(EarthGenConfig.mapMetersToTerrainY(250.0), TerrainService.terrainYAtXZ(0, 0));
    }

    @Test
    void smallCompleteLakeKeepsOneLevelAndCavePriorityAcrossChunksAndCacheResets()
            throws Exception {
        installServices(key -> patternedTile(key, true), key -> patternedTile(key, false));
        int expectedLevel = EarthGenConfig.mapMetersToTerrainY(145);
        assertEquals(WaterBodyKind.LAKE, TerrainService.inlandWaterKindAtXZ(13, 20));
        assertEquals(WaterBodyKind.LAKE, TerrainService.inlandWaterKindAtXZ(38, 20));
        assertEquals(expectedLevel, TerrainService.inlandWaterSurfaceYAtXZ(13, 20));
        assertEquals(expectedLevel, TerrainService.inlandWaterSurfaceYAtXZ(38, 20));
        assertFalse(TerrainService.isOceanAtXZ(13, 20));
        assertFalse(TerrainService.isInlandWaterInteriorAtXZ(13, 20));
        // Both centers have flat, fully wet radius-four neighborhoods. A
        // complete small-lake decision still excludes them from submersion.
        assertFalse(TerrainService.isInlandWaterInteriorAtXZ(31, 20));
        assertFalse(TerrainService.isInlandWaterInteriorAtXZ(32, 20));
        assertEquals(WaterBodyKind.NONE, TerrainService.inlandWaterKindAtXZ(11, 20));
        TerrainService.clearCaches();
        assertEquals(expectedLevel, TerrainService.inlandWaterSurfaceYAtXZ(38, 20));
        assertEquals(expectedLevel, TerrainService.inlandWaterSurfaceYAtXZ(13, 20));
        assertFalse(TerrainService.isInlandWaterInteriorAtXZ(32, 20));
        assertFalse(TerrainService.isInlandWaterInteriorAtXZ(31, 20));
    }

    @Test
    void coarseChannelsCrossTileAndChunkSeamsInEitherScanOrder() throws Exception {
        byte[] water =
                createSurfaceWaterPng((x, z) -> {
                    if (x == z || z == 70) {
                        return 0x400000AA;
                    }
                    if (x == 32 || x == 33) {
                        return 0x400000AA;
                    }
                    return 0xFFFFFFFF;
                });
        installServices(key -> createTerrariumPngForMeters(100), key -> water);
        int[][] points = {{-1, -1}, {0, 0}, {-1, 70}, {0, 70}, {32, 255}, {32, 256}, {33, 256}};
        for (int pass = 0; pass < 2; pass++) {
            TerrainService.clearCaches();
            var caches = EarthSamplingFacade.LocalTileCaches.hotPathCaches();
            for (int i = 0; i < points.length; i++) {
                int[] point = points[pass == 0 ? i : points.length - 1 - i];
                int x = point[0];
                int z = point[1];
                assertTrue(EarthSamplingFacade.sampleTerrain(x, z, caches).rawSurfaceWater());
                TerrainChunkView view = TerrainService.chunkViewAt(x, z);
                assertTrue(view.waterDataComplete());
                assertEquals(WaterBodyKind.RIVER, view.waterBodyKind(x, z));
                assertEquals(view.waterBodyKind(x, z), TerrainService.inlandWaterKindAtXZ(x, z));
            }
        }
    }

    @Test
    void coarsePondRetainsItsCoreWithoutExpandingIntoFaintPixels() throws Exception {
        byte[] water =
                createSurfaceWaterPng((x, z) -> {
                    if (x >= 30 && x <= 32 && z >= 30 && z <= 32) {
                        return 0x600000AA;
                    }
                    if (x == 29 && z == 31) {
                        return 0x500000AA;
                    }
                    return 0x010000AA;
                });
        installServices(key -> createTerrariumPngForMeters(100), key -> water);
        for (int x = 28; x <= 34; x++) {
            for (int z = 28; z <= 34; z++) {
                boolean pond = x >= 30 && x <= 32 && z >= 30 && z <= 32;
                var view = TerrainService.chunkViewAt(x, z);
                assertTrue(view.sourceWaterPixelKnownAt(x, z));
                assertEquals(pond, view.waterBodyKind(x, z) != WaterBodyKind.NONE);
            }
        }
    }

    @Test
    void missingNeighborCannotSupplyABankForACoarsePeak() throws Exception {
        byte[] water = createSurfaceWaterPng((x, z) -> x == 0 && z == 80 ? 0x400000AA : 0xFFFFFFFF);
        installServices(
                key -> createTerrariumPngForMeters(100),
                key -> {
                    if (key.x() == 127) {
                        throw new RemotePngTileStore.HttpStatusException(
                                404, URI.create("https://example.invalid/missing.png"));
                    }
                    return water;
                });
        var caches = EarthSamplingFacade.LocalTileCaches.hotPathCaches();
        var center = EarthSamplingFacade.sampleTerrain(0, 80, caches);
        assertFalse(center.rawSurfaceWater());
        assertTrue(center.surfaceWaterPixelKnown());
        assertTrue(center.surfaceWaterDataAvailable());
        assertFalse(EarthSamplingFacade.sampleTerrain(-1, 80, caches).surfaceWaterDataAvailable());
        assertFalse(TerrainService.chunkViewAt(0, 80).waterDataComplete());
    }

    @Test
    void positiveSourceRemainsLandWhenItsArtificialInlandBedFallsBelowSea() throws Exception {
        installServices(
                key -> createTerrariumPngForMeters(1), key -> createSurfaceWaterPng(0xFF0000AA));
        assertTrue(
                TerrainService.effectiveSolidTopYAtXZ(20, 20)
                        < EarthGenConfig.activeSeaLevel() - 1);
        assertFalse(TerrainService.isOceanAtXZ(20, 20));
    }

    @ParameterizedTest
    @ValueSource(ints = {9, 10, 12})
    void largeWaterInteriorRespectsConfiguredSeasonalityWithoutExtraSourceIo(int months)
            throws Exception {
        AtomicInteger terrainFetches = new AtomicInteger();
        AtomicInteger waterFetches = new AtomicInteger();
        double gradient = (12 - months) / 11.0;
        int waterColor =
                0xff000000
                        | (int) Math.round(153 * gradient) << 16
                        | (int) Math.round(217 * gradient) << 8
                        | (int) Math.round(170 + 64 * gradient);
        assertEquals(months, SurfaceWaterClassifier.seasonalityMonths(waterColor));
        installServices(
                key -> {
                    terrainFetches.incrementAndGet();
                    return createTerrariumPngForMeters(73);
                },
                key -> {
                    waterFetches.incrementAndGet();
                    return createSurfaceWaterPng(waterColor);
                });
        boolean expectedInterior = months >= InlandWaterSettings.DEFAULT.minWaterMonths();
        assertEquals(
                expectedInterior ? WaterBodyKind.RIVER : WaterBodyKind.NONE,
                TerrainService.inlandWaterKindAtXZ(0, 0));
        int terrainBefore = terrainFetches.get();
        int waterBefore = waterFetches.get();
        assertEquals(expectedInterior, TerrainService.isInlandWaterInteriorAtXZ(0, 0));
        assertEquals(expectedInterior, TerrainService.isInlandWaterInteriorAtXZ(15, 15));
        assertEquals(terrainBefore, terrainFetches.get());
        assertEquals(waterBefore, waterFetches.get());
    }

    @Test
    void oversizedFlatWaterInteriorsStayProtectedAcrossChunkSeamsAndCacheResets() throws Exception {
        installServices(
                key -> createTerrariumPngForMeters(73), key -> createSurfaceWaterPng(0xFF0000AA));
        int[] coordinates = {-1, 0, 15, 16};
        for (int x : coordinates) {
            assertEquals(
                    WaterBodyKind.RIVER,
                    TerrainService.inlandWaterKindAtXZ(x, 0),
                    "An oversized component retains the local-height fallback, not a geographic river identity");
            assertTrue(TerrainService.isInlandWaterInteriorAtXZ(x, 0));
            TerrainChunkView view = TerrainService.chunkViewAt(x, 0);
            assertTrue(view.inlandWaterInteriorAt(x, 0));
            TerrainChunkViewTest.assertPlaneParity(view);
        }
        TerrainService.clearCaches();
        for (int index = coordinates.length - 1; index >= 0; index--) {
            assertTrue(TerrainService.isInlandWaterInteriorAtXZ(coordinates[index], 0));
            assertTrue(
                    TerrainService.chunkViewAt(coordinates[index], 0)
                            .inlandWaterInteriorAt(coordinates[index], 0));
        }
    }

    private static byte[] patternedTile(TileKey key, boolean terrain) throws IOException {
        BufferedImage image = new BufferedImage(256, 256, BufferedImage.TYPE_INT_ARGB);
        int half = EarthGenConfig.halfSpanForZoom(EarthGenConfig.activeZoom());
        for (int x = 0; x < 256; x++) {
            int blockX = key.x() * 256 + x - half;
            for (int z = 0; z < 256; z++) {
                int blockZ = key.y() * 256 + z - half;
                boolean wet = blockX >= 12 && blockX < 40 && blockZ >= 12 && blockZ < 40;
                int rgb =
                        terrain
                                ? 0xff000000
                                        | encodeTerrariumRgb(wet ? (blockX < 26 ? 100 : 145) : 250)
                                : wet ? 0xFF0000AA : 0xFFFFFFFF;
                image.setRGB(x, z, rgb);
            }
        }
        ByteArrayOutputStream output = new ByteArrayOutputStream();
        assertTrue(ImageIO.write(image, "png", output));
        return output.toByteArray();
    }

    private void installServices(
            TerrariumTileService.TileDownloader terrainDownloader,
            SurfaceWaterTileService.TileDownloader waterDownloader) {
        TerrariumTileService terrariumTileService =
                TerrariumTileService.forTesting(
                        new TerrariumTileService.Config(
                                tempDir.resolve("terrarium"),
                                Executors.newSingleThreadExecutor(),
                                terrainDownloader,
                                64,
                                0,
                                EarthGenConfig.activeZoom()));
        SurfaceWaterTileService surfaceWaterTileService =
                SurfaceWaterTileService.forTesting(
                        new SurfaceWaterTileService.Config(
                                tempDir.resolve("surface-water"),
                                Executors.newSingleThreadExecutor(),
                                waterDownloader,
                                64,
                                0,
                                EarthGenConfig.activeWaterZoom()));
        TerrainServices.overrideServicesForTesting(
                terrariumTileService, null, null, surfaceWaterTileService);
    }

    private static byte[] createTerrariumPngForMeters(double meters) throws IOException {
        int rgb = encodeTerrariumRgb(meters);
        BufferedImage image =
                new BufferedImage(
                        EarthGenConfig.TILE_SIZE,
                        EarthGenConfig.TILE_SIZE,
                        BufferedImage.TYPE_INT_RGB);
        for (int y = 0; y < EarthGenConfig.TILE_SIZE; y++) {
            for (int x = 0; x < EarthGenConfig.TILE_SIZE; x++) {
                image.setRGB(x, y, rgb);
            }
        }
        ByteArrayOutputStream output = new ByteArrayOutputStream();
        assertTrue(ImageIO.write(image, "png", output));
        return output.toByteArray();
    }

    private static int encodeTerrariumRgb(double meters) {
        double shifted = meters + 32768.0;
        int red = clampByte((int) Math.floor(shifted / 256.0));
        double remainder = shifted - red * 256.0;
        int green = clampByte((int) Math.floor(remainder));
        int blue = clampByte((int) Math.floor((remainder - green) * 256.0));
        return (red << 16) | (green << 8) | blue;
    }

    private static int clampByte(int value) {
        return Math.max(0, Math.min(255, value));
    }

    private static byte[] createSurfaceWaterPng(int argb) throws IOException {
        return createSurfaceWaterPng((x, z) -> argb);
    }

    private static byte[] createSurfaceWaterPng(IntBinaryOperator argb) throws IOException {
        BufferedImage image =
                new BufferedImage(
                        EarthGenConfig.TILE_SIZE,
                        EarthGenConfig.TILE_SIZE,
                        BufferedImage.TYPE_INT_ARGB);
        for (int y = 0; y < EarthGenConfig.TILE_SIZE; y++) {
            for (int x = 0; x < EarthGenConfig.TILE_SIZE; x++) {
                image.setRGB(x, y, argb.applyAsInt(x, y));
            }
        }
        ByteArrayOutputStream output = new ByteArrayOutputStream();
        assertTrue(ImageIO.write(image, "png", output));
        return output.toByteArray();
    }
}
