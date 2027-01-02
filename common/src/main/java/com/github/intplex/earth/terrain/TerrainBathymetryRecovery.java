package com.github.intplex.earth.terrain;

import java.util.OptionalDouble;

public final class TerrainBathymetryRecovery {
    private TerrainBathymetryRecovery() {}

    public static double applyIfEligible(
            int blockX,
            int blockZ,
            int worldZoom,
            double meters,
            EcoregionProbe ecoregionProbe,
            SurfaceWaterProbe surfaceWaterProbe,
            OceanBathymetryRecovery.RecoverySampleCache recoverySampleCache,
            OceanBathymetryRecovery.SourceZoomMetersSampler sampler) {
        return applyIfEligible(
                blockX,
                blockZ,
                worldZoom,
                meters,
                ecoregionProbe,
                surfaceWaterProbe,
                recoverySampleCache,
                sampler,
                null);
    }

    static double applyIfEligible(
            int blockX,
            int blockZ,
            int worldZoom,
            double meters,
            EcoregionProbe ecoregionProbe,
            SurfaceWaterProbe surfaceWaterProbe,
            OceanBathymetryRecovery.RecoverySampleCache recoverySampleCache,
            OceanBathymetryRecovery.SourceZoomMetersSampler sampler,
            DecisionObserver observer) {
        if (!OceanBathymetryRecovery.shouldAttemptRecovery(worldZoom, meters)) {
            notifyDecision(observer, "not-eligible", null);
            return meters;
        }

        OceanBathymetryRecovery.recordRecoveryAttempted();
        EcoregionGate ecoregionGate = ecoregionProbe.readNoDataGate();
        if (ecoregionGate == EcoregionGate.UNAVAILABLE) {
            OceanBathymetryRecovery.recordGateFailedTile();
            notifyDecision(observer, "ecoregion-unavailable", null);
            return meters;
        }
        if (ecoregionGate == EcoregionGate.NOT_NO_DATA) {
            OceanBathymetryRecovery.recordGateFailedEcoregion();
            notifyDecision(observer, "ecoregion-has-data", null);
            return meters;
        }
        if (!surfaceWaterProbe.isWater()) {
            OceanBathymetryRecovery.recordGateFailedWater();
            notifyDecision(observer, "surface-water-gate-failed", null);
            return meters;
        }

        OptionalDouble recoveredMeters =
                OceanBathymetryRecovery.sampleRecoveryChainMeters(
                        blockX, blockZ, worldZoom, sampler, recoverySampleCache);
        if (recoveredMeters.isEmpty()) {
            OceanBathymetryRecovery.recordGateFailedTile();
            notifyDecision(observer, "no-negative-recovery-sample", null);
            return meters;
        }

        OceanBathymetryRecovery.recordRecoveryApplied();
        notifyDecision(observer, "applied", recoveredMeters.getAsDouble());
        return recoveredMeters.getAsDouble();
    }

    private static void notifyDecision(DecisionObserver observer, String reason, Double meters) {
        if (observer != null) {
            observer.decided(reason, meters);
        }
    }

    @FunctionalInterface
    interface DecisionObserver {
        void decided(String reason, Double meters);
    }

    public enum EcoregionGate {
        NO_DATA,
        NOT_NO_DATA,
        UNAVAILABLE
    }

    @FunctionalInterface
    public interface EcoregionProbe {
        EcoregionGate readNoDataGate();
    }

    @FunctionalInterface
    public interface SurfaceWaterProbe {
        boolean isWater();
    }
}
