package com.github.intplex.earth.terrain;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.github.intplex.earth.EarthGenConfig;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.awt.image.BufferedImage;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.HexFormat;
import java.util.List;
import java.util.concurrent.Executors;

import javax.imageio.ImageIO;

class TerrainSampleProvenanceTest {
    @TempDir Path tempDir;
    private String previousProperty;

    @BeforeEach
    void rememberProperty() {
        previousProperty = System.getProperty(TerrainSampleProvenance.ENABLE_PROPERTY);
        System.clearProperty(TerrainSampleProvenance.ENABLE_PROPERTY);
    }

    @AfterEach
    void tearDown() {
        TerrainServices.resetForTesting();
        OceanBathymetryRecovery.resetDiagnosticsForTesting();
        if (previousProperty == null) {
            System.clearProperty(TerrainSampleProvenance.ENABLE_PROPERTY);
        } else {
            System.setProperty(TerrainSampleProvenance.ENABLE_PROPERTY, previousProperty);
        }
    }

    @Test
    void replayIsDisabledByDefaultBeforeAnyRuntimeLookup() {
        assertFalse(TerrainSampleProvenance.enabled());
        assertThrows(
                IllegalStateException.class,
                () ->
                        EarthSamplingFacade.replayTerrainSample(
                                0, 0, EarthSamplingFacade.LocalTileCaches.hotPathCaches()));
    }

    @Test
    void ordinaryDecodedTilesDoNotCollectHashes() throws Exception {
        var service = install(123.0);
        var tile = service.requireTile(new TileKey(127, 127));
        assertNull(tile.sourcePngSha256());
        assertEquals(123.0, tile.sampleMeters(0, 0));
    }

    @Test
    void replayPreservesProductionValueAndHashesExactlyDecodedPng() throws Exception {
        System.setProperty(TerrainSampleProvenance.ENABLE_PROPERTY, "true");
        byte[] sourceBytes = png(123.0);
        install(sourceBytes);
        var caches = EarthSamplingFacade.LocalTileCaches.hotPathCaches();
        var ordinary = EarthSamplingFacade.sampleTerrain(-37, -53, caches);
        var replay = EarthSamplingFacade.replayTerrainSample(-37, -53, caches);
        assertEquals(TerrainSampleProvenance.PHASE, replay.phase());
        assertEquals(ordinary.terrainY(), replay.terrainY());
        assertEquals(ordinary.ocean(), replay.oceanClassified());
        assertEquals(123.0, replay.rawMeters());
        assertEquals(123.0, replay.effectiveMeters());
        assertEquals("not-configured", replay.configuredOverride().reason());
        assertEquals("zoom-below-recovery-range", replay.automaticRecovery().reason());
        assertEquals(
                HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(sourceBytes)),
                replay.primarySource().pngSha256());
        assertTrue(replay.fallbackPixels().isEmpty());
        assertEquals(-37, replay.x());
        assertEquals(-53, replay.z());
    }

    @Test
    void explicitPreviewReplayHasDistinctPhaseWithoutEnablingLegacyPostGenerationTracing()
            throws Exception {
        install(123.0);
        var replay =
                EarthSamplingFacade.replayPreviewTerrainSample(
                        -37, -53, EarthSamplingFacade.LocalTileCaches.hotPathCaches());
        assertEquals("preview-replay", replay.phase());
        assertEquals(123.0, replay.rawMeters());
        assertFalse(TerrainSampleProvenance.enabled());
        assertThrows(
                IllegalStateException.class,
                () ->
                        EarthSamplingFacade.replayTerrainSample(
                                -37, -53, EarthSamplingFacade.LocalTileCaches.hotPathCaches()));
    }

    @Test
    void configuredRulePreservingPositiveInputDoesNotClaimReplacementOrReadFallbackPixels()
            throws Exception {
        var replay = configuredReplay(123.0, -400.0);
        assertEquals("positive-input-preserved", replay.configuredOverride().reason());
        assertEquals(123.0, replay.rawMeters());
        assertEquals(123.0, replay.effectiveMeters());
        assertTrue(replay.fallbackPixels().isEmpty());
    }

    @Test
    void configuredRulePreservingNegativeInputReportsTheObservedFallbackWithoutClaimingReplacement()
            throws Exception {
        var replay = configuredReplay(-12.0, 0.0);
        assertEquals("negative-input-preserved", replay.configuredOverride().reason());
        assertEquals(-12.0, replay.rawMeters());
        assertEquals(-12.0, replay.effectiveMeters());
        assertFalse(replay.fallbackPixels().isEmpty());
        assertTrue(replay.fallbackPixels().stream().allMatch(pixel -> pixel.meters() == 0.0));
    }

    @Test
    void actualConfiguredReplacementArchivesDifferentRawAndEffectiveMetresAndFallbackPixels()
            throws Exception {
        var replay = configuredReplay(0.0, -400.0);
        assertEquals("applied", replay.configuredOverride().reason());
        assertEquals(0.0, replay.rawMeters());
        assertEquals(-400.0, replay.effectiveMeters());
        assertEquals(8, replay.configuredOverride().sourceZoom());
        assertFalse(replay.fallbackPixels().isEmpty());
    }

    @Test
    void exactZeroRemainsNumericInputWithoutClaimingAnOceanMask() throws Exception {
        System.setProperty(TerrainSampleProvenance.ENABLE_PROPERTY, "true");
        install(0.0);
        var replay =
                EarthSamplingFacade.replayTerrainSample(
                        -37, -53, EarthSamplingFacade.LocalTileCaches.hotPathCaches());
        assertEquals(0.0, replay.rawMeters());
        assertEquals(0.0, replay.effectiveMeters());
        assertEquals(EarthGenConfig.mapMetersToTerrainY(0.0), replay.terrainY());
        assertEquals("zoom-below-recovery-range", replay.automaticRecovery().reason());
        assertNotNull(replay.primarySource().pngSha256());
    }

    @Test
    void recoveryObserverReportsTheActualGateWithoutSamplingFallbacks() {
        List<String> reasons = new ArrayList<>();
        for (var gate :
                List.of(
                        TerrainBathymetryRecovery.EcoregionGate.UNAVAILABLE,
                        TerrainBathymetryRecovery.EcoregionGate.NOT_NO_DATA)) {
            double result =
                    TerrainBathymetryRecovery.applyIfEligible(
                            0,
                            0,
                            11,
                            0.0,
                            () -> gate,
                            () -> true,
                            null,
                            (zoom, key, x, y) -> {
                                throw new AssertionError(
                                        "Rejected gate must not sample a fallback");
                            },
                            (reason, value) -> {
                                reasons.add(reason);
                                assertNull(value);
                            });
            assertEquals(0.0, result);
        }
        assertEquals(List.of("ecoregion-unavailable", "ecoregion-has-data"), reasons);
    }

    @Test
    void recoveryObserverReportsWaterGateAndLeavesValueUnchanged() {
        List<String> reasons = new ArrayList<>();
        double result =
                TerrainBathymetryRecovery.applyIfEligible(
                        0,
                        0,
                        11,
                        0.0,
                        () -> TerrainBathymetryRecovery.EcoregionGate.NO_DATA,
                        () -> false,
                        null,
                        (zoom, key, x, y) -> {
                            throw new AssertionError("Water gate must not sample a fallback");
                        },
                        (reason, value) -> reasons.add(reason));
        assertEquals(0.0, result);
        assertEquals(List.of("surface-water-gate-failed"), reasons);
    }

    @Test
    void observerAndOrdinaryRecoveryChooseIdenticalValues() {
        List<Double> observed = new ArrayList<>();
        double traced =
                TerrainBathymetryRecovery.applyIfEligible(
                        101,
                        -53,
                        11,
                        0.0,
                        () -> TerrainBathymetryRecovery.EcoregionGate.NO_DATA,
                        () -> true,
                        null,
                        (zoom, key, x, y) -> -800.0,
                        (reason, value) -> {
                            assertEquals("applied", reason);
                            observed.add(value);
                        });
        double ordinary =
                TerrainBathymetryRecovery.applyIfEligible(
                        101,
                        -53,
                        11,
                        0.0,
                        () -> TerrainBathymetryRecovery.EcoregionGate.NO_DATA,
                        () -> true,
                        null,
                        (zoom, key, x, y) -> -800.0);
        assertEquals(ordinary, traced);
        assertEquals(List.of(-800.0), observed);
    }

    @Test
    void zeroFallbackIsRecordedAsUnavailableRatherThanAnAppliedRecovery() {
        List<String> reasons = new ArrayList<>();
        double result =
                TerrainBathymetryRecovery.applyIfEligible(
                        101,
                        -53,
                        11,
                        0.0,
                        () -> TerrainBathymetryRecovery.EcoregionGate.NO_DATA,
                        () -> true,
                        null,
                        (zoom, key, x, y) -> 0.0,
                        (reason, value) -> {
                            reasons.add(reason);
                            assertNull(value);
                        });
        assertEquals(0.0, result);
        assertEquals(List.of("no-negative-recovery-sample"), reasons);
    }

    private TerrariumTileService install(double meters) throws IOException {
        return install(png(meters));
    }

    private TerrainSampleProvenance configuredReplay(double primary, double recovery)
            throws IOException {
        EarthGenConfig.setActiveZoom(9);
        byte[] primaryBytes = png(primary);
        byte[] recoveryBytes = png(recovery);
        var terrain =
                TerrariumTileService.forTesting(
                        new TerrariumTileService.Config(
                                tempDir.resolve("terrain"),
                                Executors.newSingleThreadExecutor(),
                                key -> primaryBytes,
                                8,
                                0,
                                9));
        var source =
                TerrariumTileService.forTesting(
                        new TerrariumTileService.Config(
                                tempDir.resolve("source"),
                                Executors.newSingleThreadExecutor(),
                                key -> recoveryBytes,
                                8,
                                0,
                                8));
        byte[] waterBytes = png(0.0);
        var water =
                SurfaceWaterTileService.forTesting(
                        new SurfaceWaterTileService.Config(
                                tempDir.resolve("water"),
                                Executors.newSingleThreadExecutor(),
                                key -> waterBytes,
                                8,
                                0,
                                EarthGenConfig.waterSourceZoomForWorldZoom(9)));
        TerrainServices.overrideServicesForTesting(terrain, source, null, water);
        var point = EarthGenConfig.geoToBlock(36.2, 35.5, 9).orElseThrow();
        var caches = EarthSamplingFacade.LocalTileCaches.hotPathCaches();
        var ordinary = EarthSamplingFacade.sampleTerrain(point.x(), point.z(), caches);
        var replay = EarthSamplingFacade.replayPreviewTerrainSample(point.x(), point.z(), caches);
        assertEquals(ordinary.terrainY(), replay.terrainY());
        assertEquals(ordinary.ocean(), replay.oceanClassified());
        return replay;
    }

    private TerrariumTileService install(byte[] sourceBytes) throws IOException {
        EarthGenConfig.setActiveZoom(8);
        var terrain =
                TerrariumTileService.forTesting(
                        new TerrariumTileService.Config(
                                tempDir.resolve("terrain"),
                                Executors.newSingleThreadExecutor(),
                                key -> sourceBytes,
                                8,
                                0,
                                8));
        byte[] waterBytes = png(0.0);
        var water =
                SurfaceWaterTileService.forTesting(
                        new SurfaceWaterTileService.Config(
                                tempDir.resolve("water"),
                                Executors.newSingleThreadExecutor(),
                                key -> waterBytes,
                                8,
                                0,
                                EarthGenConfig.waterSourceZoomForWorldZoom(8)));
        TerrainServices.overrideServicesForTesting(terrain, null, null, water);
        return terrain;
    }

    private static byte[] png(double meters) throws IOException {
        int encoded = (int) ((meters + 32768.0) * 256.0);
        var image =
                new BufferedImage(
                        EarthGenConfig.TILE_SIZE,
                        EarthGenConfig.TILE_SIZE,
                        BufferedImage.TYPE_INT_RGB);
        int[] pixels = new int[EarthGenConfig.TILE_SIZE * EarthGenConfig.TILE_SIZE];
        java.util.Arrays.fill(pixels, encoded);
        image.setRGB(
                0,
                0,
                EarthGenConfig.TILE_SIZE,
                EarthGenConfig.TILE_SIZE,
                pixels,
                0,
                EarthGenConfig.TILE_SIZE);
        var output = new ByteArrayOutputStream();
        assertTrue(ImageIO.write(image, "png", output));
        return output.toByteArray();
    }
}
