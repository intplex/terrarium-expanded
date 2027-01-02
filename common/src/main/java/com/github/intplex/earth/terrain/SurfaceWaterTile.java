package com.github.intplex.earth.terrain;

import com.github.intplex.earth.EarthGenConfig;

import java.awt.image.BufferedImage;

public final class SurfaceWaterTile implements WeightedCacheValue {
    private final TileKey key;
    // Water uses the low nibble for 1–12 months and the high nibble for
    // opacity. Zero months leaves distinct codes for unknown and known dry.
    private static final int KNOWN_DRY = 0x10;
    private final byte[] pixels;

    public SurfaceWaterTile(TileKey key, BufferedImage image) {
        if (image.getWidth() != EarthGenConfig.TILE_SIZE
                || image.getHeight() != EarthGenConfig.TILE_SIZE) {
            throw new IllegalArgumentException(
                    "Unexpected tile dimensions for "
                            + key
                            + ": "
                            + image.getWidth()
                            + "x"
                            + image.getHeight());
        }
        this.key = key;
        int[] packed =
                image.getRGB(0, 0, image.getWidth(), image.getHeight(), null, 0, image.getWidth());
        this.pixels = new byte[packed.length];
        for (int i = 0; i < packed.length; i++) {
            int months = SurfaceWaterClassifier.seasonalityMonths(packed[i]);
            if (months > 0) {
                pixels[i] = (byte) (months | ((packed[i] >>> 24) & 0xF0));
            } else if (SurfaceWaterClassifier.isKnownPixel(packed[i])) {
                pixels[i] = KNOWN_DRY;
            }
        }
    }

    public TileKey key() {
        return key;
    }

    public int seasonalityMonthsAt(int localX, int localY) {
        return pixels[localY * EarthGenConfig.TILE_SIZE + localX] & 0x0F;
    }

    public boolean isKnownAt(int localX, int localY) {
        return pixels[localY * EarthGenConfig.TILE_SIZE + localX] != 0;
    }

    /** Lower bound of the alpha band for a pixel already identified as water. */
    int opacityBandAt(int localX, int localY) {
        return pixels[localY * EarthGenConfig.TILE_SIZE + localX] & 0xF0;
    }

    int waterOpacityAt(int localX, int localY, int minWaterMonths) {
        return isWaterAt(localX, localY, minWaterMonths) ? opacityBandAt(localX, localY) : 0;
    }

    public boolean isWaterAt(int localX, int localY, int minWaterMonths) {
        int threshold = Math.max(1, Math.min(12, minWaterMonths));
        return seasonalityMonthsAt(localX, localY) >= threshold;
    }

    @Override
    public int estimatedBytes() {
        return pixels.length;
    }
}
