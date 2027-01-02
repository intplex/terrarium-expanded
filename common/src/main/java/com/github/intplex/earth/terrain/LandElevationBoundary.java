package com.github.intplex.earth.terrain;

import com.github.intplex.earth.EarthGenConfig;

/** Matches recovered relief to surrounding primary land without changing valid primary columns. */
final class LandElevationBoundary {
    static final int RADIUS = 8;
    private static final int[][] DIRECTIONS = {{-1, 0}, {1, 0}, {0, -1}, {0, 1}};

    private LandElevationBoundary() {}

    static double conditionMeters(
            int blockX,
            int blockZ,
            int worldZoom,
            int sourceZoom,
            double recovered,
            OceanBathymetryRecovery.SourceZoomMetersSampler finer,
            PrimarySampler primaryLand) {
        int halfSpan = EarthGenConfig.halfSpanForZoom(worldZoom);
        double weightedBias = 0.0;
        double totalWeight = 0.0;
        int nearest = RADIUS + 1;
        for (int[] direction : DIRECTIONS) {
            for (int distance = 1; distance < RADIUS; distance++) {
                int x = blockX + direction[0] * distance;
                int z = blockZ + direction[1] * distance;
                if (x < -halfSpan || x >= halfSpan || z < -halfSpan || z >= halfSpan) {
                    break;
                }
                Double primary = primaryLand.sampleMeters(x, z);
                // Never bridge water or unavailable land evidence to reach a distant anchor.
                if (primary == null || !Double.isFinite(primary)) {
                    break;
                }
                if (primary <= 0.0) {
                    continue;
                }
                double fine =
                        LandElevationRecovery.sampleMeters(x, z, worldZoom, sourceZoom, finer);
                if (fine > 0.0) {
                    double t = (RADIUS - distance) / (double) (RADIUS - 1);
                    double compactWeight = t * t * (3.0 - 2.0 * t);
                    double weight = compactWeight / (distance * distance);
                    weightedBias += (primary - fine) * weight;
                    totalWeight += weight;
                    nearest = Math.min(nearest, distance);
                }
                break;
            }
        }
        if (totalWeight == 0.0) {
            return recovered;
        }
        double t = (RADIUS - nearest) / (double) (RADIUS - 1);
        double influence = t * t * (3.0 - 2.0 * t);
        return Math.max(0.0, recovered + influence * weightedBias / totalWeight);
    }

    @FunctionalInterface
    interface PrimarySampler {
        /** Returns raw primary metres on known land, or null at water/unknown positions. */
        Double sampleMeters(int blockX, int blockZ);
    }
}
