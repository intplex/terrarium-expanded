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
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicBoolean;

import javax.imageio.ImageIO;

class TerrainServiceBathymetryRecoveryTest {
    @TempDir Path tempDir;

    @AfterEach
    void tearDown() {
        TerrainServices.resetForTesting();
    }

    @Test
    void recoveryAppliesWhenAllGatesPassAtZoomEleven() throws Exception {
        installServices(11, 0.0, -2000.0, 0x000000, 0xFF0000AA);

        int terrainY = TerrainService.terrainYAtXZ(0, 0);

        assertEquals(EarthGenConfig.mapMetersToTerrainY(-2000.0), terrainY);
        assertTrue(terrainY < EarthGenConfig.SEA_LEVEL);
    }

    @Test
    void recoveryUsesZoomTenBeforeZoomEightAtZoomTwelve() throws Exception {
        installServices(
                12,
                key -> createTerrariumPngForMeters(0.0),
                Map.of(
                        OceanBathymetryRecovery.SOURCE_ZOOM,
                                key -> createTerrariumPngForMeters(-1200.0),
                        OceanBathymetryRecovery.FALLBACK_SOURCE_ZOOM,
                                key -> createTerrariumPngForMeters(-3600.0)),
                0x000000,
                key -> createSurfaceWaterPng(0xFF0000AA));

        int terrainY = TerrainService.terrainYAtXZ(0, 0);

        assertEquals(EarthGenConfig.mapMetersToTerrainY(-1200.0), terrainY);
    }

    @Test
    void recoveryFallsBackToZoomEightWhenZoomTenReturnsZero() throws Exception {
        installServices(
                12,
                key -> createTerrariumPngForMeters(0.0),
                Map.of(
                        OceanBathymetryRecovery.SOURCE_ZOOM,
                                key -> createTerrariumPngForMeters(0.0),
                        OceanBathymetryRecovery.FALLBACK_SOURCE_ZOOM,
                                key -> createTerrariumPngForMeters(-2800.0)),
                0x000000,
                key -> createSurfaceWaterPng(0xFF0000AA));

        int terrainY = TerrainService.terrainYAtXZ(0, 0);

        assertEquals(EarthGenConfig.mapMetersToTerrainY(-2800.0), terrainY);
    }

    @Test
    void recoveryIgnoresPositiveFallbackSources() throws Exception {
        installServices(
                12,
                key -> createTerrariumPngForMeters(0.0),
                Map.of(
                        OceanBathymetryRecovery.SOURCE_ZOOM,
                                key -> createTerrariumPngForMeters(300.0),
                        OceanBathymetryRecovery.FALLBACK_SOURCE_ZOOM,
                                key -> createTerrariumPngForMeters(600.0)),
                0x000000,
                key -> createSurfaceWaterPng(0xFF0000AA));

        int terrainY = TerrainService.terrainYAtXZ(0, 0);

        assertEquals(EarthGenConfig.mapMetersToTerrainY(0.0), terrainY);
    }

    @Test
    void waterGateFailureKeepsSeaLevelPlain() throws Exception {
        installServices(11, 0.0, -2000.0, 0x000000, 0xFFFFFFFF);

        int terrainY = TerrainService.terrainYAtXZ(0, 0);

        assertEquals(EarthGenConfig.mapMetersToTerrainY(0.0), terrainY);
    }

    @Test
    void ecoregionGateFailureKeepsSeaLevelPlain() throws Exception {
        installServices(11, 0.0, -2000.0, 0x112233, 0xFF0000AA);

        int terrainY = TerrainService.terrainYAtXZ(0, 0);

        assertEquals(EarthGenConfig.mapMetersToTerrainY(0.0), terrainY);
    }

    @Test
    void zoomTenNeverUsesRecovery() throws Exception {
        installServices(10, 0.0, -2000.0, 0x000000, 0xFF0000AA);

        int terrainY = TerrainService.terrainYAtXZ(0, 0);

        assertEquals(EarthGenConfig.mapMetersToTerrainY(0.0), terrainY);
    }

    @Test
    void nonZeroTerrariumMetersNeverUseRecovery() throws Exception {
        installServices(11, -5.0, -2000.0, 0x000000, 0xFF0000AA);

        int terrainY = TerrainService.terrainYAtXZ(0, 0);

        assertEquals(EarthGenConfig.mapMetersToTerrainY(-5.0), terrainY);
    }

    @Test
    void failedSurfaceWaterConfirmationAbortsRecovery() throws Exception {
        AtomicBoolean unavailable = new AtomicBoolean(true);
        installServices(
                11,
                0.0,
                -2000.0,
                0x000000,
                key -> {
                    if (unavailable.get()) {
                        throw new IOException("synthetic water fetch failure");
                    }
                    return createSurfaceWaterPng(0xFF0000AA);
                });

        assertThrows(IllegalStateException.class, () -> TerrainService.terrainYAtXZ(0, 0));
        unavailable.set(false);
        assertEquals(
                EarthGenConfig.mapMetersToTerrainY(-2000.0), TerrainService.terrainYAtXZ(0, 0));
    }

    @Test
    void badTileRecoveryAppliesAtZoomNineFromZoomEight() throws Exception {
        installServices(
                9,
                key -> createTerrariumPngForMeters(0.0),
                key -> createTerrariumPngForMeters(-200.0),
                8,
                0x112233,
                key -> createSurfaceWaterPng(0xFFFFFFFF));

        int blockX = blockFromTilePixel(9, 306, 8);
        int blockZ = blockFromTilePixel(9, 200, 8);
        int terrainY = TerrainService.terrainYAtXZ(blockX, blockZ);

        assertEquals(EarthGenConfig.mapMetersToTerrainY(-200.0), terrainY);
    }

    @ParameterizedTest
    @ValueSource(ints = {8, 9, 10, 11, 12})
    void arcticResolvesPositiveAndZeroOffshoreSamplesAtEveryWorldScale(int zoom) throws Exception {
        installServices(
                zoom,
                key -> createTerrariumPngForMeters(key.x() < (70 << (zoom - 8)) ? 0.0 : 14.66),
                key -> createTerrariumPngForMeters(-200.0),
                6,
                0x112233,
                key -> createSurfaceWaterPng(0xFFFFFFFF));
        var coastline = TerrainServices.requireContext().services().coastline();
        assertEquals(0L, coastline.weightBytes());
        for (var point :
                new EarthGenConfig.BlockCoordinates[] {
                    EarthGenConfig.geoToBlock(81.344258, -67.729529, zoom).orElseThrow(),
                    EarthGenConfig.geoToBlock(81.490, -89.044, zoom).orElseThrow()
                }) {
            assertTrue(TerrainService.isOceanAtXZ(point.x(), point.z()));
            assertEquals(
                    EarthGenConfig.mapMetersToTerrainY(-200.0),
                    TerrainService.terrainYAtXZ(point.x(), point.z()));
            TerrainChunkViewTest.assertPlaneParity(
                    TerrainService.chunkViewAt(point.x(), point.z()));
        }
        assertTrue(coastline.weightBytes() > 0);
        TerrainService.clearCaches();
        assertEquals(0L, coastline.weightBytes());
    }

    @Test
    void arcticPreservesPositiveLandWithoutReadingCoarseSource() throws Exception {
        installServices(
                8,
                key -> createTerrariumPngForMeters(1000.0),
                key -> {
                    throw new AssertionError("Positive Arctic land must keep its primary source");
                },
                6,
                0x112233,
                key -> createSurfaceWaterPng(0xFFFFFFFF));
        var point = EarthGenConfig.geoToBlock(73.0, -98.0, 8).orElseThrow();
        // The full chunk snapshot also samples neighbouring ocean columns which require a depth
        // tile.
        var probe =
                EarthSamplingFacade.sampleTerrain(
                        point.x(), point.z(), EarthSamplingFacade.LocalTileCaches.hotPathCaches());
        assertFalse(probe.ocean());
        assertEquals(EarthGenConfig.mapMetersToTerrainY(1000.0), probe.terrainY());
    }

    @Test
    void mixedArcticSnapshotPreservesLandAndRepairsAdjacentPositiveOcean() throws Exception {
        installServices(
                8,
                key -> createTerrariumPngForMeters(1000.0),
                key -> createTerrariumPngForMeters(-200.0),
                6,
                0x112233,
                key -> createSurfaceWaterPng(0xFFFFFFFF));
        var point = EarthGenConfig.geoToBlock(73.0, -98.0, 8).orElseThrow();
        assertFalse(TerrainService.isOceanAtXZ(point.x(), point.z()));
        assertEquals(
                EarthGenConfig.mapMetersToTerrainY(1000.0),
                TerrainService.terrainYAtXZ(point.x(), point.z()));
        assertTrue(
                TerrainServices.requireContext()
                                .services()
                                .terrainSourceTileService(6)
                                .currentMemoryCacheWeightBytes()
                        > 0);
    }

    @Test
    void outsideArcticCanadaEastCoastKeepsItsPreviousBathymetryRule() throws Exception {
        installServices(
                8,
                key -> createTerrariumPngForMeters(0.0),
                key -> createTerrariumPngForMeters(-260.0),
                7,
                0x112233,
                key -> createSurfaceWaterPng(0xFFFFFFFF));
        var point = EarthGenConfig.geoToBlock(60.0, -85.0, 8).orElseThrow();
        assertEquals(
                EarthGenConfig.mapMetersToTerrainY(-260.0),
                TerrainService.terrainYAtXZ(point.x(), point.z()));
        assertEquals(0, TerrainServices.requireContext().services().coastline().weightBytes());
    }

    @ParameterizedTest
    @ValueSource(doubles = {0.0, 100.0})
    void coarseShorelineCannotRaiseExistingBathymetryToSeaLevel(double sourceMeters)
            throws Exception {
        installServices(
                8,
                key -> createTerrariumPngForMeters(-200.0),
                key -> createTerrariumPngForMeters(sourceMeters),
                7,
                0x112233,
                key -> createSurfaceWaterPng(0xFFFFFFFF));
        var point = EarthGenConfig.geoToBlock(60.0, -85.0, 8).orElseThrow();
        assertEquals(
                EarthGenConfig.mapMetersToTerrainY(-200.0),
                TerrainService.terrainYAtXZ(point.x(), point.z()));
        assertTrue(
                TerrainServices.requireContext()
                                .services()
                                .terrainSourceTileService(7)
                                .currentMemoryCacheWeightBytes()
                        > 0);
    }

    @Test
    void unavailableArcticSourceFailsAndCanRetryWithoutInventingSeaLevel() throws Exception {
        AtomicBoolean unavailable = new AtomicBoolean(true);
        installServices(
                8,
                key -> createTerrariumPngForMeters(0.0),
                key -> {
                    if (unavailable.get()) {
                        throw new IOException("synthetic zoom-six source failure");
                    }
                    return createTerrariumPngForMeters(-200.0);
                },
                6,
                0x112233,
                key -> createSurfaceWaterPng(0xFFFFFFFF));
        var point = EarthGenConfig.geoToBlock(81.490, -89.044, 8).orElseThrow();
        assertThrows(
                IllegalStateException.class,
                () -> TerrainService.terrainYAtXZ(point.x(), point.z()));
        unavailable.set(false);
        assertEquals(
                EarthGenConfig.mapMetersToTerrainY(-200.0),
                TerrainService.terrainYAtXZ(point.x(), point.z()));
    }

    @Test
    void arcticRecoveryDoesNotReplaceZeroOutsideTheConfiguredRegion() throws Exception {
        installServices(
                8,
                key -> createTerrariumPngForMeters(0.0),
                key -> {
                    throw new AssertionError(
                            "No Arctic recovery is configured outside the configured region");
                },
                7,
                0x112233,
                key -> createSurfaceWaterPng(0xFFFFFFFF));
        var point = EarthGenConfig.geoToBlock(73.0, -160.0, 8).orElseThrow();
        assertEquals(
                EarthGenConfig.mapMetersToTerrainY(0.0),
                TerrainService.terrainYAtXZ(point.x(), point.z()));
        assertEquals(0, TerrainServices.requireContext().services().coastline().weightBytes());
    }

    @Test
    void authoritativeCoastSeparatesZeroLandFromShallowOceanWithoutAutomaticRetry()
            throws Exception {
        installServices(
                12,
                key -> createTerrariumPngForMeters(0.0),
                key -> createTerrariumPngForMeters(400.0),
                6,
                0x000000,
                key -> createSurfaceWaterPng(0xFF0000AA));
        var caches = EarthSamplingFacade.LocalTileCaches.hotPathCaches();
        var sea = EarthGenConfig.geoToBlock(81.490, -89.044, 12).orElseThrow();
        var land = EarthGenConfig.geoToBlock(81.41, -89.044, 12).orElseThrow();
        var wet = EarthSamplingFacade.sampleTerrain(sea.x(), sea.z(), caches);
        var dry = EarthSamplingFacade.sampleTerrain(land.x(), land.z(), caches);
        assertTrue(wet.ocean());
        assertEquals(EarthGenConfig.activeSeaLevel() - 2, wet.terrainY());
        assertFalse(dry.ocean());
        assertEquals(EarthGenConfig.activeSeaLevel() - 1, dry.terrainY());
    }

    @Test
    void badTileRecoveryOnlyAppliesForBathymetry() throws Exception {
        installServices(
                9,
                key -> createTerrariumPngForMeters(1000.0),
                key -> createTerrariumPngForMeters(-200.0),
                8,
                0x112233,
                key -> createSurfaceWaterPng(0xFFFFFFFF));

        int blockX = blockFromTilePixel(9, 306, 8);
        int blockZ = blockFromTilePixel(9, 200, 8);
        int terrainY = TerrainService.terrainYAtXZ(blockX, blockZ);

        assertEquals(EarthGenConfig.mapMetersToTerrainY(1000.0), terrainY);
    }

    @Test
    void badTileRecoveryDoesNotAffectTilesOutsideRegistry() throws Exception {
        installServices(
                9,
                key -> createTerrariumPngForMeters(1000.0),
                key -> createTerrariumPngForMeters(-200.0),
                8,
                0x112233,
                key -> createSurfaceWaterPng(0xFFFFFFFF));

        int blockX = blockFromTilePixel(9, 304, 8);
        int blockZ = blockFromTilePixel(9, 200, 8);
        int terrainY = TerrainService.terrainYAtXZ(blockX, blockZ);

        assertEquals(EarthGenConfig.mapMetersToTerrainY(1000.0), terrainY);
    }

    @Test
    void badTileRecoveryAbortsWhenSourceTilesFailAndCanRetry() throws Exception {
        AtomicBoolean unavailable = new AtomicBoolean(true);
        installServices(
                9,
                key -> createTerrariumPngForMeters(0.0),
                key -> {
                    if (unavailable.get()) {
                        throw new IOException("synthetic source failure");
                    }
                    return createTerrariumPngForMeters(-200.0);
                },
                8,
                0x112233,
                key -> createSurfaceWaterPng(0xFFFFFFFF));

        int blockX = blockFromTilePixel(9, 306, 8);
        int blockZ = blockFromTilePixel(9, 200, 8);
        assertThrows(
                IllegalStateException.class, () -> TerrainService.terrainYAtXZ(blockX, blockZ));
        unavailable.set(false);
        assertEquals(
                EarthGenConfig.mapMetersToTerrainY(-200.0),
                TerrainService.terrainYAtXZ(blockX, blockZ));
    }

    @Test
    void oceanRecoverySourceFailureAbortsInsteadOfUsingAnotherZoomOrZeroHeight() throws Exception {
        AtomicBoolean unavailable = new AtomicBoolean(true);
        installServices(
                12,
                key -> createTerrariumPngForMeters(0.0),
                Map.of(
                        OceanBathymetryRecovery.SOURCE_ZOOM,
                                key -> {
                                    if (unavailable.get()) {
                                        throw new IOException("synthetic recovery source failure");
                                    }
                                    return createTerrariumPngForMeters(-1200.0);
                                },
                        OceanBathymetryRecovery.FALLBACK_SOURCE_ZOOM,
                                key -> createTerrariumPngForMeters(-3600.0)),
                0x000000,
                key -> createSurfaceWaterPng(0xFF0000AA));

        assertThrows(IllegalStateException.class, () -> TerrainService.terrainYAtXZ(0, 0));
        unavailable.set(false);
        assertEquals(
                EarthGenConfig.mapMetersToTerrainY(-1200.0), TerrainService.terrainYAtXZ(0, 0));
    }

    private void installServices(
            int zoom,
            double activeMeters,
            double recoveryMeters,
            int ecoregionColorRgb,
            int surfaceWaterArgb)
            throws IOException {
        installServices(
                zoom,
                key -> createTerrariumPngForMeters(activeMeters),
                key -> createTerrariumPngForMeters(recoveryMeters),
                OceanBathymetryRecovery.SOURCE_ZOOM,
                ecoregionColorRgb,
                key -> createSurfaceWaterPng(surfaceWaterArgb));
    }

    private void installServices(
            int zoom,
            double activeMeters,
            double recoveryMeters,
            int ecoregionColorRgb,
            SurfaceWaterTileService.TileDownloader surfaceWaterDownloader)
            throws IOException {
        installServices(
                zoom,
                key -> createTerrariumPngForMeters(activeMeters),
                key -> createTerrariumPngForMeters(recoveryMeters),
                OceanBathymetryRecovery.SOURCE_ZOOM,
                ecoregionColorRgb,
                surfaceWaterDownloader);
    }

    private void installServices(
            int zoom,
            TerrariumTileService.TileDownloader activeTerrainDownloader,
            TerrariumTileService.TileDownloader sourceTerrainDownloader,
            int sourceZoom,
            int ecoregionColorRgb,
            SurfaceWaterTileService.TileDownloader surfaceWaterDownloader)
            throws IOException {
        installServices(
                zoom,
                activeTerrainDownloader,
                Map.of(sourceZoom, sourceTerrainDownloader),
                ecoregionColorRgb,
                surfaceWaterDownloader);
    }

    private void installServices(
            int zoom,
            TerrariumTileService.TileDownloader activeTerrainDownloader,
            Map<Integer, TerrariumTileService.TileDownloader> sourceTerrainDownloaders,
            int ecoregionColorRgb,
            SurfaceWaterTileService.TileDownloader surfaceWaterDownloader)
            throws IOException {
        if (sourceTerrainDownloaders.containsKey(6) || sourceTerrainDownloaders.containsKey(7)) {
            // Run the real service from a pre-populated test cache with no external network
            // dependency.
            String url = "http://127.0.0.1:1/test";
            Path config = Files.createDirectories(tempDir.resolve("config"));
            Files.writeString(
                    config.resolve(TerrariumRuntimeConfig.FILE_NAME),
                    "tiles.coastline.base_url=" + url);
            for (String path : new String[] {"19/5.bin.gz", "16/5.bin.gz", "14/12.bin.gz"}) {
                Path target = OsmCoastlineResolver.cacheRoot(tempDir, url).resolve(path);
                Files.createDirectories(target.getParent());
                try (var stream = getClass().getResourceAsStream("/coastline/6/" + path)) {
                    Files.copy(stream, target);
                }
            }
            TerrainServices.bootstrap(tempDir);
        }
        EarthGenConfig.setActiveZoom(zoom);
        TerrariumTileService activeTerrainService =
                TerrariumTileService.forTesting(
                        new TerrariumTileService.Config(
                                tempDir.resolve("terrarium-active"),
                                Executors.newSingleThreadExecutor(),
                                activeTerrainDownloader,
                                64,
                                0,
                                zoom));
        Map<Integer, TerrariumTileService> sourceTerrainServices = new LinkedHashMap<>();
        for (Map.Entry<Integer, TerrariumTileService.TileDownloader> entry :
                sourceTerrainDownloaders.entrySet()) {
            int sourceZoom = entry.getKey();
            sourceTerrainServices.put(
                    sourceZoom,
                    TerrariumTileService.forTesting(
                            new TerrariumTileService.Config(
                                    tempDir.resolve("terrarium-source-" + sourceZoom),
                                    Executors.newSingleThreadExecutor(),
                                    entry.getValue(),
                                    64,
                                    0,
                                    sourceZoom)));
        }
        EcoregionTileService ecoregionTileService =
                EcoregionTileService.forTesting(
                        new EcoregionTileService.Config(
                                tempDir.resolve("ecoregion"),
                                Executors.newSingleThreadExecutor(),
                                key -> createEcoregionPng(ecoregionColorRgb),
                                32,
                                0));
        SurfaceWaterTileService surfaceWaterTileService =
                SurfaceWaterTileService.forTesting(
                        new SurfaceWaterTileService.Config(
                                tempDir.resolve("surface-water"),
                                Executors.newSingleThreadExecutor(),
                                surfaceWaterDownloader,
                                64,
                                0,
                                EarthGenConfig.waterSourceZoomForWorldZoom(zoom)));

        TerrainServices.overrideSupplementalTerrainServicesForTesting(
                activeTerrainService,
                sourceTerrainServices,
                ecoregionTileService,
                surfaceWaterTileService);
        TerrainService.clearCaches();
    }

    private static int blockFromTilePixel(int zoom, int tileCoordinate, int pixelCoordinate) {
        int globalPixel = tileCoordinate * EarthGenConfig.TILE_SIZE + pixelCoordinate;
        return globalPixel - EarthGenConfig.halfSpanForZoom(zoom);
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
        ImageIO.write(image, "png", output);
        return output.toByteArray();
    }

    private static byte[] createEcoregionPng(int colorRgb) throws IOException {
        BufferedImage image =
                new BufferedImage(
                        EarthGenConfig.ECOREGION_REDUCED_TILE_SIZE,
                        EarthGenConfig.ECOREGION_REDUCED_TILE_SIZE,
                        BufferedImage.TYPE_INT_RGB);
        for (int y = 0; y < EarthGenConfig.ECOREGION_REDUCED_TILE_SIZE; y++) {
            for (int x = 0; x < EarthGenConfig.ECOREGION_REDUCED_TILE_SIZE; x++) {
                image.setRGB(x, y, colorRgb);
            }
        }
        ByteArrayOutputStream output = new ByteArrayOutputStream();
        ImageIO.write(image, "png", output);
        return output.toByteArray();
    }

    private static byte[] createSurfaceWaterPng(int argb) throws IOException {
        BufferedImage image =
                new BufferedImage(
                        EarthGenConfig.TILE_SIZE,
                        EarthGenConfig.TILE_SIZE,
                        BufferedImage.TYPE_INT_ARGB);
        for (int y = 0; y < EarthGenConfig.TILE_SIZE; y++) {
            for (int x = 0; x < EarthGenConfig.TILE_SIZE; x++) {
                image.setRGB(x, y, argb);
            }
        }
        ByteArrayOutputStream output = new ByteArrayOutputStream();
        ImageIO.write(image, "png", output);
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
}
