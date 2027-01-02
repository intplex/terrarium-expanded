package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertDoesNotThrow;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.awt.image.BufferedImage;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;

import javax.imageio.ImageIO;

class SquaremapCollectorTest {
    @TempDir Path temporary;

    @Test
    void negativeTileBoundaryAndZeroAreNorthUpWithoutRotation() throws Exception {
        RegionBounds bounds = bounds(-514, -2, -2, 2);
        Path tiles = Files.createDirectories(temporary.resolve("tiles/3")).getParent();
        for (int rz = -1; rz <= 0; rz++) {
            for (int rx = -2; rx <= -1; rx++) {
                tile(tiles, rx, rz, false);
            }
        }
        Path output = temporary.resolve("surface.png");
        var metadata = SquaremapCollector.stitch(tiles, 3, bounds, output, temporary);
        BufferedImage image = ImageIO.read(output.toFile());
        assertEquals(512, image.getWidth());
        assertEquals(4, image.getHeight());
        assertEquals(color(-514, -2), image.getRGB(0, 0));
        assertEquals(color(-3, -2), image.getRGB(511, 0));
        assertEquals(color(-514, 1), image.getRGB(0, 3));
        assertEquals(color(-3, 1), image.getRGB(511, 3));
        assertEquals(4, metadata.getAsJsonArray("tiles").size());
        assertEquals(2048, metadata.get("coveredColumns").getAsInt());
    }

    @Test
    void crossingZeroUsesMinusOneLocalPixel511AndConfiguredZoom() throws Exception {
        Path tiles = Files.createDirectories(temporary.resolve("tiles/3")).getParent();
        for (int rz = -1; rz <= 0; rz++) {
            for (int rx = -1; rx <= 0; rx++) {
                tile(tiles, rx, rz, false);
            }
        }
        Path output = temporary.resolve("surface.png");
        SquaremapCollector.stitch(tiles, 3, bounds(-1, -1, 2, 2), output, temporary);
        BufferedImage image = ImageIO.read(output.toFile());
        assertEquals(color(-1, -1), image.getRGB(0, 0));
        assertEquals(color(0, 0), image.getRGB(1, 1));
        assertThrows(
                IOException.class,
                () -> SquaremapCollector.stitch(tiles, 0, bounds(-1, -1, 2, 2), output, temporary));
    }

    @Test
    void missingCorruptOrTransparentScoredCoverageCannotPass() throws Exception {
        Path tiles = Files.createDirectories(temporary.resolve("tiles/3")).getParent();
        Path output = temporary.resolve("surface.png");
        RegionBounds bounds = bounds(0, 0, 16, 16);
        assertThrows(
                IOException.class,
                () -> SquaremapCollector.stitch(tiles, 3, bounds, output, temporary));
        Files.writeString(tiles.resolve("3/0_0.png"), "broken");
        assertThrows(
                IOException.class,
                () -> SquaremapCollector.stitch(tiles, 3, bounds, output, temporary));
        tile(tiles, 0, 0, true);
        assertThrows(
                IOException.class,
                () -> SquaremapCollector.stitch(tiles, 3, bounds, output, temporary));
        assertFalse(Files.exists(output));
    }

    @Test
    void freshRunRejectsEvenValidOldTiles() throws Exception {
        Path tiles = Files.createDirectories(temporary.resolve("tiles/3")).getParent();
        SquaremapCollector.assertFreshTiles(tiles);
        tile(tiles, -1, 0, false);
        assertThrows(IOException.class, () -> SquaremapCollector.assertFreshTiles(tiles));
    }

    @Test
    void liveWriteBarrierCannotCompleteBeforeAnEarlierWriteReturns() throws Exception {
        try (var executor = Executors.newSingleThreadExecutor()) {
            CountDownLatch entered = new CountDownLatch(1), release = new CountDownLatch(1);
            executor.execute(() -> {
                entered.countDown();
                try {
                    release.await();
                } catch (InterruptedException failure) {
                    Thread.currentThread().interrupt();
                }
            });
            assertTrue(entered.await(5, TimeUnit.SECONDS));
            var barrier = SquaremapCollector.enqueueWriteBarrier(executor);
            try {
                assertFalse(barrier.isDone());
            } finally {
                release.countDown();
            }
            barrier.get(5, TimeUnit.SECONDS);
            assertTrue(barrier.isDone());
            assertFalse(executor.isShutdown());
        }
    }

    @Test
    void pinnedProcessedCounterIncludesAbsentNorthSentinelsButTotalsRemainExact() {
        RegionBounds bounds = bounds(5904, -224, 6160, 32);
        assertDoesNotThrow(() -> SquaremapCollector.validateRenderCounters(bounds, 256, 364, 4, 4));
        assertDoesNotThrow(() -> SquaremapCollector.validateRenderCounters(bounds, 256, 256, 4, 4));
        assertThrows(
                IllegalStateException.class,
                () -> SquaremapCollector.validateRenderCounters(bounds, 255, 364, 4, 4));
        assertThrows(
                IllegalStateException.class,
                () -> SquaremapCollector.validateRenderCounters(bounds, 256, 255, 4, 4));
        assertThrows(
                IllegalStateException.class,
                () -> SquaremapCollector.validateRenderCounters(bounds, 256, 385, 4, 4));
        assertThrows(
                IllegalStateException.class,
                () -> SquaremapCollector.validateRenderCounters(bounds, 256, 364, 4, 3));
    }

    @Test
    void paddedRenderCountersAndScoredRasterHaveIndependentBounds() throws Exception {
        RegionBounds interior = bounds(0, 0, 16, 16), render = bounds(-16, -16, 16, 16);
        assertDoesNotThrow(() -> SquaremapCollector.validateRenderCounters(render, 4, 4, 4, 4));
        assertThrows(
                IllegalStateException.class,
                () -> SquaremapCollector.validateRenderCounters(interior, 4, 4, 4, 4));
        Path tiles = Files.createDirectories(temporary.resolve("tiles/3")).getParent();
        for (int rz = -1; rz <= 0; rz++) {
            for (int rx = -1; rx <= 0; rx++) {
                tile(tiles, rx, rz, false);
            }
        }
        Path output = temporary.resolve("surface.png");
        var metadata = SquaremapCollector.stitch(tiles, 3, interior, output, temporary);
        assertEquals(16, metadata.get("width").getAsInt());
        assertEquals(16, metadata.get("height").getAsInt());
        assertEquals(1, metadata.getAsJsonArray("tiles").size());
        assertEquals(color(0, 0), ImageIO.read(output.toFile()).getRGB(0, 0));
    }

    private static RegionBounds bounds(int x0, int z0, int x1, int z1) {
        return new RegionBounds(x0, z0, x1, z1, 1, 8, 0, 0, "test");
    }

    private static int color(int x, int z) {
        return 0xff000000
                | ((x & 255) << 16)
                | ((z & 255) << 8)
                | ((Math.floorDiv(x, 512) ^ Math.floorDiv(z, 512)) & 255);
    }

    private static void tile(Path tiles, int rx, int rz, boolean hole) throws Exception {
        BufferedImage image = new BufferedImage(512, 512, BufferedImage.TYPE_INT_ARGB);
        for (int v = 0; v < 512; v++) {
            for (int u = 0; u < 512; u++) {
                image.setRGB(u, v, color(rx * 512 + u, rz * 512 + v));
            }
        }
        if (hole) {
            image.setRGB(8, 8, 0);
        }
        ImageIO.write(image, "PNG", tiles.resolve("3/" + rx + "_" + rz + ".png").toFile());
    }
}
