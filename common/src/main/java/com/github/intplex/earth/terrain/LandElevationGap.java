package com.github.intplex.earth.terrain;

import com.github.intplex.earth.EarthGenConfig;

/** Repairs narrow negative DEM gaps across finer source tile seams on mask-confirmed land. */
final class LandElevationGap {
    private static final int RADIUS = LandElevationBoundary.RADIUS;
    private static final int[][] AXES = {{1, 0}, {0, 1}};

    private LandElevationGap() {}

    static Recovery recoverMeters(
            int blockX,
            int blockZ,
            int worldZoom,
            OceanBathymetryRecovery.SourceZoomMetersSampler sampler,
            LandElevationBoundary.PrimarySampler primaryLand) {
        Recovery best = null;
        int shortestSpan = Integer.MAX_VALUE;
        for (int[] axis : AXES) {
            Anchor before =
                    anchor(blockX, blockZ, -axis[0], -axis[1], worldZoom, sampler, primaryLand);
            if (before == null) {
                continue;
            }
            Anchor after =
                    anchor(blockX, blockZ, axis[0], axis[1], worldZoom, sampler, primaryLand);
            if (after == null) {
                continue;
            }
            int span = before.distance() + after.distance();
            if (span >= shortestSpan) {
                continue;
            }
            for (int sourceZoom =
                            Math.max(
                                    worldZoom + 1,
                                    Math.max(before.sourceZoom(), after.sourceZoom()));
                    sourceZoom <= EarthGenConfig.MAX_ZOOM;
                    sourceZoom++) {
                if (!crossesFinerSourceSeam(
                        blockX, blockZ, axis, worldZoom, sourceZoom, before, after)) {
                    continue;
                }
                double beforeMeters =
                        metersAtSource(
                                blockX,
                                blockZ,
                                -axis[0],
                                -axis[1],
                                worldZoom,
                                sourceZoom,
                                before,
                                sampler);
                double afterMeters =
                        metersAtSource(
                                blockX,
                                blockZ,
                                axis[0],
                                axis[1],
                                worldZoom,
                                sourceZoom,
                                after,
                                sampler);
                if (beforeMeters <= 0.0 || afterMeters <= 0.0) {
                    continue;
                }
                // First-positive levels may differ across a source defect. Both
                // endpoints must be observed positive at this common source level.
                // Never interpolate values from different resolutions or generated columns.
                double meters =
                        (beforeMeters * after.distance() + afterMeters * before.distance()) / span;
                best = new Recovery(meters, sourceZoom);
                shortestSpan = span;
                break;
            }
        }
        return best;
    }

    private static double metersAtSource(
            int blockX,
            int blockZ,
            int dx,
            int dz,
            int worldZoom,
            int sourceZoom,
            Anchor anchor,
            OceanBathymetryRecovery.SourceZoomMetersSampler sampler) {
        return anchor.sourceZoom() == sourceZoom
                ? anchor.meters()
                : LandElevationRecovery.sampleMeters(
                        blockX + dx * anchor.distance(),
                        blockZ + dz * anchor.distance(),
                        worldZoom,
                        sourceZoom,
                        sampler);
    }

    private static boolean crossesFinerSourceSeam(
            int blockX,
            int blockZ,
            int[] axis,
            int worldZoom,
            int sourceZoom,
            Anchor before,
            Anchor after) {
        if (sourceZoom <= worldZoom) {
            return false;
        }
        int coordinate = axis[0] != 0 ? blockX : blockZ;
        int global = coordinate + EarthGenConfig.halfSpanForZoom(worldZoom);
        int shift = sourceZoom - worldZoom;
        int firstTile = ((global - before.distance()) << shift) / EarthGenConfig.TILE_SIZE;
        int lastTile = ((global + after.distance()) << shift) / EarthGenConfig.TILE_SIZE;
        // Ordinary below-sea-level land depressions inside a source tile are not
        // evidence of the observed cross-tile strip defect and remain unchanged.
        return firstTile != lastTile;
    }

    private static Anchor anchor(
            int blockX,
            int blockZ,
            int dx,
            int dz,
            int worldZoom,
            OceanBathymetryRecovery.SourceZoomMetersSampler sampler,
            LandElevationBoundary.PrimarySampler primaryLand) {
        int halfSpan = EarthGenConfig.halfSpanForZoom(worldZoom);
        for (int distance = 1; distance < RADIUS; distance++) {
            int x = blockX + dx * distance;
            int z = blockZ + dz * distance;
            if (x < -halfSpan || x >= halfSpan || z < -halfSpan || z >= halfSpan) {
                break;
            }
            Double primary = primaryLand.sampleMeters(x, z);
            // A coast or missing mask/primary observation is a barrier, not a hole
            // that may be crossed to find convenient high ground farther away.
            if (primary == null || !Double.isFinite(primary)) {
                break;
            }
            if (primary > 0.0) {
                return new Anchor(primary, worldZoom, distance);
            }
            boolean negativeOnly = primary < 0.0;
            for (int zoom = worldZoom + 1; zoom <= EarthGenConfig.MAX_ZOOM; zoom++) {
                double meters = LandElevationRecovery.sampleMeters(x, z, worldZoom, zoom, sampler);
                if (meters > 0.0) {
                    return new Anchor(meters, zoom, distance);
                }
                negativeOnly &= meters < 0.0;
            }
            // A genuine zero-metre shoreline/flat is not evidence of a negative
            // DEM void. Leave it and any unbracketed/broad negative area unchanged.
            if (!negativeOnly) {
                break;
            }
        }
        return null;
    }

    record Recovery(double meters, int sourceZoom) {}

    private record Anchor(double meters, int sourceZoom, int distance) {}
}
