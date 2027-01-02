package com.github.intplex.earth.terrain;

import java.util.ArrayList;
import java.util.List;

/**
 * A bounded diagnostic replay of the production sampler, never a claim about the bytes originally
 * consumed while generating a saved chunk. Normal generation does not allocate these records.
 */
public record TerrainSampleProvenance(
        int x,
        int z,
        int targetZoom,
        String phase,
        boolean inBounds,
        Double rawMeters,
        Double effectiveMeters,
        Integer terrainY,
        Boolean oceanClassified,
        Boolean rawSurfaceWater,
        Boolean surfaceWaterDataAvailable,
        Boolean sampledSurfaceWater,
        Boolean sampledSurfaceWaterDataAvailable,
        Boolean sampledSurfaceWaterPixelKnown,
        Integer projectedPixelX,
        Integer projectedPixelY,
        Boolean seamPixelPatched,
        SourcePixel primarySource,
        List<SourcePixel> fallbackPixels,
        RecoveryDecision configuredOverride,
        RecoveryDecision automaticRecovery) {
    public static final String ENABLE_PROPERTY = "terrarium.visualTest.sourceProvenance";
    public static final String PHASE = "post-generation-production-replay";
    public static final String PREVIEW_PHASE = "preview-replay";

    public static boolean enabled() {
        return Boolean.getBoolean(ENABLE_PROPERTY);
    }

    /** PNG hash identifies the bytes decoded into this exact sampled tile. */
    public record SourcePixel(
            String stage,
            int zoom,
            int tileX,
            int tileZ,
            int pixelX,
            int pixelY,
            double meters,
            String pngSha256) {}

    public record RecoveryDecision(String reason, Integer sourceZoom, Double resultMeters) {}

    static final class Builder {
        final int x;
        final int z;
        final int zoom;
        final String phase;
        Double rawMeters;
        Double effectiveMeters;
        Integer projectedX;
        Integer projectedY;
        Boolean sampledWater;
        Boolean sampledWaterAvailable;
        Boolean sampledWaterPixelKnown;
        SourcePixel primary;
        final List<SourcePixel> fallback = new ArrayList<>(12);
        RecoveryDecision configured = new RecoveryDecision("not-configured", null, null);
        RecoveryDecision automatic = new RecoveryDecision("not-eligible", null, null);

        Builder(int x, int z, int zoom) {
            this(x, z, zoom, PHASE);
        }

        Builder(int x, int z, int zoom, String phase) {
            this.x = x;
            this.z = z;
            this.zoom = zoom;
            this.phase = phase;
        }

        void primary(TerrariumTile tile, int pixelX, int pixelY, double meters) {
            rawMeters = meters;
            primary = pixel("primary", zoom, tile, pixelX, pixelY, meters);
        }

        void fallback(
                String stage,
                int sourceZoom,
                TerrariumTile tile,
                int pixelX,
                int pixelY,
                double meters) {
            fallback.add(pixel(stage, sourceZoom, tile, pixelX, pixelY, meters));
        }

        private static SourcePixel pixel(
                String stage, int zoom, TerrariumTile tile, int x, int y, double meters) {
            return new SourcePixel(
                    stage,
                    zoom,
                    tile.key().x(),
                    tile.key().y(),
                    x,
                    y,
                    meters,
                    tile.sourcePngSha256());
        }

        TerrainSampleProvenance finish(EarthSamplingResult.TerrainProbe probe) {
            return new TerrainSampleProvenance(
                    x,
                    z,
                    zoom,
                    phase,
                    probe.inBounds(),
                    rawMeters,
                    effectiveMeters,
                    probe.inBounds() ? probe.terrainY() : null,
                    probe.inBounds() ? probe.ocean() : null,
                    probe.inBounds() ? probe.rawSurfaceWater() : null,
                    probe.inBounds() ? probe.surfaceWaterDataAvailable() : null,
                    sampledWater,
                    sampledWaterAvailable,
                    sampledWaterPixelKnown,
                    projectedX,
                    projectedY,
                    primary == null ? null : !Integer.valueOf(primary.pixelX()).equals(projectedX),
                    primary,
                    List.copyOf(fallback),
                    configured,
                    automatic);
        }
    }
}
