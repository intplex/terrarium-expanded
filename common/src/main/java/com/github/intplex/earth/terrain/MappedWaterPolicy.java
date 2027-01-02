package com.github.intplex.earth.terrain;

/**
 * Read-only mapped-water decisions shared by generation adapters and diagnostics. Callers supply
 * the dimension and generator identity; these candidates do not establish physical bed support,
 * carved openings or fluid connectivity.
 */
public final class MappedWaterPolicy {
    public static final int NO_SURFACE_WATER = Integer.MIN_VALUE;

    private MappedWaterPolicy() {}

    public static boolean inlandWaterPlacementEnabled(
            boolean enabled, boolean stableEarthNoiseSettings) {
        return enabled && stableEarthNoiseSettings;
    }

    /** Ocean classification can remain true even when there is no water band. */
    public static boolean hasOceanWaterBand(int solidTopY, int seaLevel, boolean ocean) {
        return ocean && solidTopY < seaLevel - 1;
    }

    /** Allocation-free candidate height, or {@link #NO_SURFACE_WATER} when absent. */
    public static int mappedWaterSurfaceY(
            int solidTopY, int seaLevel, boolean ocean, boolean hasInlandWater, int inlandWaterY) {
        boolean oceanBand = hasOceanWaterBand(solidTopY, seaLevel, ocean);
        if (!hasInlandWater) {
            return oceanBand ? seaLevel - 1 : NO_SURFACE_WATER;
        }
        return oceanBand ? Math.max(seaLevel - 1, inlandWaterY) : inlandWaterY;
    }

    /** Nullable diagnostic form; null means no mapped surface candidate. */
    public static Integer mappedWaterSurface(
            int solidTopY, int seaLevel, boolean ocean, Integer inlandWaterY) {
        if (inlandWaterY == null && !hasOceanWaterBand(solidTopY, seaLevel, ocean)) {
            return null;
        }
        return mappedWaterSurfaceY(
                solidTopY,
                seaLevel,
                ocean,
                inlandWaterY != null,
                inlandWaterY == null ? 0 : inlandWaterY);
    }

    public static boolean inBuildRange(int y, int minY, int maxYExclusive) {
        return y >= minY && y < maxYExclusive;
    }

    public static int permittedWaterCeiling(
            int solidTopY, Integer mappedSurface, int minY, int maxYExclusive) {
        return mappedSurface != null && inBuildRange(mappedSurface, minY, maxYExclusive)
                ? mappedSurface
                : solidTopY;
    }

    /** Inland candidates never seed the ocean-only source repair. */
    public static Integer oceanRepairSeedSurface(
            int solidTopY, int seaLevel, boolean ocean, int minY, int maxYExclusive) {
        return hasOceanWaterBand(solidTopY, seaLevel, ocean)
                        && inBuildRange(seaLevel - 1, minY, maxYExclusive)
                ? seaLevel - 1
                : null;
    }

    public static boolean hasInlandWaterBand(
            int solidTopY, int inlandWaterY, int minY, int maxYExclusive) {
        return inBuildRange(inlandWaterY, minY, maxYExclusive)
                && inBuildRange(solidTopY, minY, maxYExclusive)
                && solidTopY < inlandWaterY;
    }

    public static Integer inlandBandMin(
            int solidTopY, Integer inlandWaterY, int minY, int maxYExclusive) {
        return inlandWaterY != null
                        && hasInlandWaterBand(solidTopY, inlandWaterY, minY, maxYExclusive)
                ? solidTopY + 1
                : null;
    }
}
