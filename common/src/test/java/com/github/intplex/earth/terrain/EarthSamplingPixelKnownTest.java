package com.github.intplex.earth.terrain;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.github.intplex.earth.EarthGenConfig;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.awt.image.BufferedImage;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.nio.file.Path;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicInteger;

import javax.imageio.ImageIO;

class EarthSamplingPixelKnownTest {
    @TempDir Path tempDir;

    @AfterEach
    void tearDown() {
        TerrainServices.resetForTesting();
    }

    @Test
    void legacyProbesAndReusedLegacySettersDoNotInventPerPixelEvidence() {
        var legacy = new EarthSamplingResult.TerrainProbe(true, 63, false, true, true);
        assertTrue(legacy.surfaceWaterDataAvailable());
        assertFalse(legacy.surfaceWaterPixelKnown());

        var mutable = new EarthSamplingFacade.MutableTerrainProbe();
        mutable.set(true, 64, false, false, true, true);
        assertTrue(mutable.surfaceWaterPixelKnown());
        assertTrue(mutable.toProbe().surfaceWaterPixelKnown());
        mutable.set(true, 65, false, true, true);
        assertFalse(
                mutable.surfaceWaterPixelKnown(),
                "A legacy write must clear prior scratch evidence");
        assertFalse(mutable.toProbe().surfaceWaterPixelKnown());
        assertTrue(mutable.toProbe().rawSurfaceWater());
        assertTrue(mutable.toProbe().surfaceWaterDataAvailable());
        assertFalse(EarthSamplingResult.TerrainProbe.OUT_OF_BOUNDS.surfaceWaterPixelKnown());
    }

    @Test
    void decodedLoadedTilePreservesTileAvailabilityWhileSeparatingUnknownPixelsWithoutExtraFetches()
            throws Exception {
        AtomicInteger terrainFetches = new AtomicInteger();
        AtomicInteger waterFetches = new AtomicInteger();
        installServices(terrainFetches, waterFetches);
        var caches = EarthSamplingFacade.LocalTileCaches.hotPathCaches();

        var dry = EarthSamplingFacade.sampleTerrain(0, 0, caches);
        var noData = EarthSamplingFacade.sampleTerrain(1, 0, caches);
        var water = EarthSamplingFacade.sampleTerrain(2, 0, caches);
        var partial = EarthSamplingFacade.sampleTerrain(3, 0, caches);
        var unsupportedColor = EarthSamplingFacade.sampleTerrain(4, 0, caches);

        for (var probe :
                new EarthSamplingResult.TerrainProbe[] {
                    dry, noData, water, partial, unsupportedColor
                }) {
            assertTrue(probe.inBounds());
            assertTrue(
                    probe.surfaceWaterDataAvailable(),
                    "Tile availability is independent of pixel validity");
        }
        assertTrue(dry.surfaceWaterPixelKnown());
        assertFalse(dry.rawSurfaceWater());
        assertFalse(noData.surfaceWaterPixelKnown());
        assertFalse(noData.rawSurfaceWater());
        assertTrue(water.surfaceWaterPixelKnown());
        assertTrue(water.rawSurfaceWater());
        assertTrue(partial.surfaceWaterPixelKnown());
        assertTrue(partial.rawSurfaceWater(), "Half-opacity water needs no neighborhood lookup");
        assertFalse(unsupportedColor.surfaceWaterPixelKnown());
        assertFalse(unsupportedColor.rawSurfaceWater());
        assertEquals(1, terrainFetches.get());
        assertEquals(
                1, waterFetches.get(), "The known-pixel bit must use the already decoded tile");
    }

    @Test
    void faintWaterKeepsItsSourceReadingButDoesNotBecomeInlandWater() throws Exception {
        AtomicInteger waterFetches = new AtomicInteger();
        installServices(new AtomicInteger(), waterFetches);
        var caches = EarthSamplingFacade.LocalTileCaches.hotPathCaches();
        var out = new EarthSamplingFacade.MutableTerrainProbe();
        var context = TerrainServices.requireContext();
        assertTrue(EarthSamplingFacade.sampleSurfaceWater(5, 0, caches).isWater());
        EarthSamplingFacade.sampleTerrainInto(context, 5, 0, caches, out);
        assertTrue(out.seasonalWater());
        assertTrue(out.surfaceWaterDataAvailable());
        assertTrue(out.surfaceWaterPixelKnown());
        assertFalse(out.rawSurfaceWater());
        var replay = EarthSamplingFacade.replayPreviewTerrainSample(5, 0, caches);
        assertEquals(Boolean.TRUE, replay.sampledSurfaceWater());
        assertEquals(Boolean.FALSE, replay.rawSurfaceWater());
        assertEquals(1, waterFetches.get());
        EarthSamplingFacade.sampleTerrainInto(context, EarthGenConfig.halfSpan(), 0, caches, out);
        assertFalse(out.seasonalWater());
    }

    @Test
    void actualSamplerClearsScratchKnownStateOnUnknownAndOutOfBoundsCoordinates() throws Exception {
        installServices(new AtomicInteger(), new AtomicInteger());
        var context = TerrainServices.requireContext();
        var caches = EarthSamplingFacade.LocalTileCaches.hotPathCaches();
        var out = new EarthSamplingFacade.MutableTerrainProbe();

        EarthSamplingFacade.sampleTerrainInto(context, 2, 0, caches, out);
        assertTrue(out.surfaceWaterPixelKnown());
        EarthSamplingFacade.sampleTerrainInto(context, 1, 0, caches, out);
        assertFalse(out.surfaceWaterPixelKnown());
        assertTrue(out.surfaceWaterDataAvailable());
        EarthSamplingFacade.sampleTerrainInto(context, 0, 0, caches, out);
        assertTrue(out.surfaceWaterPixelKnown());
        EarthSamplingFacade.sampleTerrainInto(
                context, EarthGenConfig.halfSpan() + 16, 0, caches, out);
        assertFalse(out.inBounds());
        assertFalse(out.surfaceWaterPixelKnown());
        assertFalse(out.toProbe().surfaceWaterPixelKnown());
    }

    private void installServices(AtomicInteger terrainFetches, AtomicInteger waterFetches)
            throws IOException {
        byte[] terrain = png(false);
        byte[] water = png(true);
        var terrainService =
                TerrariumTileService.forTesting(
                        new TerrariumTileService.Config(
                                tempDir.resolve("terrain"),
                                Executors.newSingleThreadExecutor(),
                                key -> {
                                    terrainFetches.incrementAndGet();
                                    return terrain;
                                },
                                64,
                                0,
                                EarthGenConfig.activeZoom()));
        var waterService =
                SurfaceWaterTileService.forTesting(
                        new SurfaceWaterTileService.Config(
                                tempDir.resolve("water"),
                                Executors.newSingleThreadExecutor(),
                                key -> {
                                    waterFetches.incrementAndGet();
                                    return water;
                                },
                                64,
                                0,
                                EarthGenConfig.activeWaterZoom()));
        TerrainServices.overrideServicesForTesting(terrainService, null, null, waterService);
    }

    @Test
    void previewReplayRetainsObservedUnknownWaterPixelWithoutClaimingMissingTile()
            throws Exception {
        AtomicInteger terrainFetches = new AtomicInteger();
        AtomicInteger waterFetches = new AtomicInteger();
        installServices(terrainFetches, waterFetches);
        var caches = EarthSamplingFacade.LocalTileCaches.hotPathCaches();
        var known = EarthSamplingFacade.replayPreviewTerrainSample(0, 0, caches);
        var unknown = EarthSamplingFacade.replayPreviewTerrainSample(1, 0, caches);
        assertEquals(Boolean.TRUE, known.sampledSurfaceWaterPixelKnown());
        assertEquals(Boolean.FALSE, unknown.sampledSurfaceWaterPixelKnown());
        assertEquals(Boolean.TRUE, unknown.sampledSurfaceWaterDataAvailable());
        assertEquals("preview-replay", unknown.phase());
        assertEquals(1, terrainFetches.get());
        assertEquals(1, waterFetches.get());
    }

    private static byte[] png(boolean water) throws IOException {
        int size = EarthGenConfig.TILE_SIZE;
        BufferedImage image = new BufferedImage(size, size, BufferedImage.TYPE_INT_ARGB);
        if (water) {
            image.setRGB(0, 0, 0xFFFFFFFF);
            image.setRGB(1, 0, 0xFFCCCCCC);
            image.setRGB(2, 0, 0xFF0000AA);
            image.setRGB(3, 0, 0x800000AA);
            image.setRGB(4, 0, 0xFFFF0000);
            image.setRGB(5, 0, 0x010000AA);
        } else {
            for (int z = 0; z < size; z++) {
                for (int x = 0; x < size; x++) {
                    image.setRGB(x, z, 0xFF806400); // Terrarium: 100 positive meters.
                }
            }
        }
        ByteArrayOutputStream output = new ByteArrayOutputStream();
        assertTrue(ImageIO.write(image, "png", output));
        return output.toByteArray();
    }
}
