package com.github.intplex.earth.terrain;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.github.intplex.earth.EarthGenConfig;

import org.junit.jupiter.api.Test;

import java.awt.image.BufferedImage;

class SurfaceWaterTileTest {
    @Test
    void packingPreservesOpacityBandsAndKeepsTheSeasonalityGateSeparate() {
        BufferedImage image = new BufferedImage(256, 256, BufferedImage.TYPE_INT_ARGB);
        for (int alpha = 0; alpha <= 255; alpha++) {
            image.setRGB(alpha, 0, (alpha << 24) | 0x0000AA);
            image.setRGB(alpha, 1, (alpha << 24) | 0x99D9EA);
            image.setRGB(alpha, 2, (alpha << 24) | 0xFFFFFF);
        }
        SurfaceWaterTile tile = new SurfaceWaterTile(new TileKey(0, 0), image);
        for (int alpha = 0; alpha <= 255; alpha++) {
            assertEquals(alpha > 0, tile.isKnownAt(alpha, 0));
            assertEquals(alpha > 0 ? 12 : 0, tile.seasonalityMonthsAt(alpha, 0));
            assertEquals(alpha & 0xF0, tile.waterOpacityAt(alpha, 0, 12));
            assertEquals(alpha & 0xF0, tile.waterOpacityAt(alpha, 1, 1));
            assertEquals(0, tile.waterOpacityAt(alpha, 1, 2));
            assertEquals(alpha > 0, tile.isKnownAt(alpha, 2));
            assertEquals(0, tile.waterOpacityAt(alpha, 2, 1));
        }
    }

    @Test
    void seasonalityAndWaterClassificationMatchClassifier() {
        BufferedImage image =
                new BufferedImage(
                        EarthGenConfig.TILE_SIZE,
                        EarthGenConfig.TILE_SIZE,
                        BufferedImage.TYPE_INT_ARGB);
        image.setRGB(0, 0, 0xFFFFFFFF);
        image.setRGB(1, 0, 0xFF0000AA);
        image.setRGB(2, 0, 0xFF99D9EA);
        image.setRGB(3, 0, 0x00FFFFFF);
        image.setRGB(10, 10, 0xFF4477CC);

        SurfaceWaterTile tile = new SurfaceWaterTile(new TileKey(0, 0), image);
        assertSeasonality(tile, 0, 0, 0xFFFFFFFF);
        assertSeasonality(tile, 1, 0, 0xFF0000AA);
        assertSeasonality(tile, 2, 0, 0xFF99D9EA);
        assertSeasonality(tile, 3, 0, 0x00FFFFFF);
        assertSeasonality(tile, 10, 10, 0xFF4477CC);
    }

    @Test
    void estimatedBytesKeepsOnePackedBytePerPixel() {
        BufferedImage image =
                new BufferedImage(
                        EarthGenConfig.TILE_SIZE,
                        EarthGenConfig.TILE_SIZE,
                        BufferedImage.TYPE_INT_ARGB);
        SurfaceWaterTile tile = new SurfaceWaterTile(new TileKey(1, 2), image);
        assertEquals(EarthGenConfig.TILE_SIZE * EarthGenConfig.TILE_SIZE, tile.estimatedBytes());
        assertTrue(tile.estimatedBytes() > 0);
    }

    @Test
    void knownPixelFlagsStayIndependentOfMonthsAcrossRowBoundaries() {
        BufferedImage image =
                new BufferedImage(
                        EarthGenConfig.TILE_SIZE,
                        EarthGenConfig.TILE_SIZE,
                        BufferedImage.TYPE_INT_ARGB);
        image.setRGB(63, 0, 0xFFFFFFFF);
        image.setRGB(64, 0, 0xFF0000AA);
        image.setRGB(255, 0, 0xFFCCCCCC);
        image.setRGB(0, 1, 0xFFFFFFFF);
        image.setRGB(255, 255, 0xFF99D9EA);
        image.setRGB(254, 255, 0x800000AA);
        SurfaceWaterTile tile = new SurfaceWaterTile(new TileKey(1, 2), image);

        assertTrue(tile.isKnownAt(63, 0));
        assertTrue(tile.isKnownAt(64, 0));
        assertFalse(tile.isKnownAt(62, 0));
        assertFalse(tile.isKnownAt(65, 0));
        assertFalse(tile.isKnownAt(255, 0));
        assertTrue(tile.isKnownAt(0, 1));
        assertTrue(tile.isKnownAt(255, 255));
        assertTrue(tile.isKnownAt(254, 255));
        assertTrue(
                tile.isWaterAt(254, 255, 10),
                "Per-pixel validity must not change legacy water classification");
    }

    private static void assertSeasonality(SurfaceWaterTile tile, int x, int y, int argb) {
        int expectedMonths = SurfaceWaterClassifier.seasonalityMonths(argb);
        assertEquals(expectedMonths, tile.seasonalityMonthsAt(x, y));
        assertEquals(SurfaceWaterClassifier.isWater(argb, 10), tile.isWaterAt(x, y, 10));
    }
}
