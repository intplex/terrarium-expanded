package com.github.intplex.earth.terrain;

import com.github.intplex.earth.EarthGenConfig;

import java.util.OptionalDouble;

/** Refines nonpositive DEM observations only after a coastline mask establishes land. */
final class LandElevationRecovery {
    private LandElevationRecovery() {}

    static double recoverMeters(
            int blockX,
            int blockZ,
            int worldZoom,
            double primary,
            OceanBathymetryRecovery.SourceZoomMetersSampler sampler,
            LandElevationBoundary.PrimarySampler primaryLand,
            RecoveryObserver observer) {
        if (!Double.isFinite(primary)) {
            throw new IllegalArgumentException("Land elevation must be finite");
        }
        if (primary > 0.0) {
            return primary;
        }
        boolean negativeGap = primary < 0.0 && worldZoom < EarthGenConfig.MAX_ZOOM;
        for (int sourceZoom = worldZoom + 1; sourceZoom <= EarthGenConfig.MAX_ZOOM; sourceZoom++) {
            int zoom = sourceZoom;
            double meters = sampleMeters(blockX, blockZ, worldZoom, zoom, sampler);
            negativeGap &= meters < 0.0;
            if (meters > 0.0) {
                double conditioned =
                        LandElevationBoundary.conditionMeters(
                                blockX, blockZ, worldZoom, zoom, meters, sampler, primaryLand);
                if (observer != null) {
                    if (conditioned == meters) {
                        observer.recovered(zoom, meters);
                    } else {
                        observer.conditioned(zoom, conditioned);
                    }
                }
                return conditioned;
            }
        }
        if (negativeGap) {
            LandElevationGap.Recovery gap =
                    LandElevationGap.recoverMeters(blockX, blockZ, worldZoom, sampler, primaryLand);
            if (gap != null) {
                double conditioned =
                        LandElevationBoundary.conditionMeters(
                                blockX,
                                blockZ,
                                worldZoom,
                                gap.sourceZoom(),
                                gap.meters(),
                                sampler,
                                primaryLand);
                if (observer != null) {
                    observer.gapRecovered(gap.sourceZoom(), conditioned);
                }
                return conditioned;
            }
        }
        // A valid zero-height coast, or a finer ocean pixel straddling the shore,
        // must stay dry at sea level when the authoritative mask says land.
        return 0.0;
    }

    static double sampleMeters(
            int blockX,
            int blockZ,
            int worldZoom,
            int sourceZoom,
            OceanBathymetryRecovery.SourceZoomMetersSampler sampler) {
        OptionalDouble sampled =
                OceanBathymetryRecovery.sampleBilinearMeters(
                        blockX,
                        blockZ,
                        worldZoom,
                        sourceZoom,
                        (key, x, y) -> sampler.sampleMeters(sourceZoom, key, x, y),
                        OceanBathymetryRecovery.InterpolationClamp.UNCLAMPED);
        if (sampled.isEmpty() || !Double.isFinite(sampled.getAsDouble())) {
            throw new TileUnavailableException(
                    "Required land elevation unavailable at zoom " + sourceZoom);
        }
        return sampled.getAsDouble();
    }

    @FunctionalInterface
    interface RecoveryObserver {
        void recovered(int sourceZoom, double meters);

        default void conditioned(int sourceZoom, double meters) {
            recovered(sourceZoom, meters);
        }

        default void gapRecovered(int sourceZoom, double meters) {
            conditioned(sourceZoom, meters);
        }
    }
}
