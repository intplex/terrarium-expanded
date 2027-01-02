package com.github.intplex.earth.terrain;

import java.util.Objects;

/** Optional single-cell water corrections from an unchanged source neighborhood. */
final class InlandWaterRefinement {
    private InlandWaterRefinement() {}

    /** The caller still applies physical bed/cave rules; source arrays are never changed. */
    static Result refine(
            boolean[] inBounds,
            boolean[] available,
            boolean[] knownPixel,
            int[] sourceY,
            boolean[] ocean,
            boolean[] rawWater,
            int stride,
            int centerX,
            int centerZ,
            Column current,
            boolean suppression,
            boolean infill,
            int minY,
            int maxYExclusive) {
        Objects.requireNonNull(current, "current");
        Result unchanged = new Result(current, Change.NONE);
        boolean correctionsEnabled = suppression || infill;
        if (!correctionsEnabled || current.kind() == WaterBodyKind.LAKE) {
            return unchanged;
        }
        if (!validLayout(
                inBounds,
                available,
                knownPixel,
                sourceY,
                ocean,
                rawWater,
                stride,
                centerX,
                centerZ)) {
            return unchanged;
        }
        if (minY >= maxYExclusive) {
            return unchanged;
        }
        boolean terrainWithinBounds = inRange(current.terrainY(), minY, maxYExclusive);
        boolean bedWithinBounds = inRange(current.solidTopY(), minY, maxYExclusive);
        if (!terrainWithinBounds || !bedWithinBounds) {
            return unchanged;
        }
        if (current.water()) {
            boolean waterHeadWithinBounds = validHead(current.surfaceY(), minY, maxYExclusive);
            boolean bedBelowWater = current.solidTopY() < current.surfaceY();
            if (!waterHeadWithinBounds || !bedBelowWater) {
                return unchanged;
            }
        }

        int center = centerX * stride + centerZ;
        int wetNeighbors = 0;
        int commonHead = 0;
        boolean sameWetHead = true;
        for (int dx = -1; dx <= 1; dx++) {
            for (int dz = -1; dz <= 1; dz++) {
                int index = (centerX + dx) * stride + centerZ + dz;
                boolean observedColumn = inBounds[index] && available[index] && knownPixel[index];
                boolean inlandColumnWithinBounds =
                        !ocean[index] && inRange(sourceY[index], minY, maxYExclusive);
                if (!observedColumn || !inlandColumnWithinBounds) {
                    return unchanged;
                }
                boolean centerColumn = dx == 0 && dz == 0;
                if (centerColumn || !rawWater[index]) {
                    continue;
                }
                if (wetNeighbors == 0) {
                    commonHead = sourceY[index];
                } else if (sourceY[index] != commonHead) {
                    sameWetHead = false;
                }
                wetNeighbors++;
            }
        }

        boolean surroundedBySameLevelWater = wetNeighbors == 8 && sameWetHead;
        boolean supportedNeighborWaterLevel =
                surroundedBySameLevelWater && validHead(commonHead, minY, maxYExclusive);
        boolean canSuppressCenter = suppression && current.water() && rawWater[center];
        if (canSuppressCenter) {
            if (wetNeighbors == 0) {
                // Suppress the candidate without adding or removing solid
                // terrain. The existing bed remains the terrain envelope.
                return new Result(
                        new Column(
                                WaterBodyKind.NONE, current.terrainY(), minY, current.solidTopY()),
                        Change.ISOLATED_WATER_SUPPRESSED);
            }
            boolean oneBlockAboveNeighbors = (long) sourceY[center] == (long) commonHead + 1;
            boolean stillAtOriginalHead =
                    current.surfaceY() == sourceY[center] && current.terrainY() == sourceY[center];
            if (supportedNeighborWaterLevel && oneBlockAboveNeighbors && stillAtOriginalHead) {
                return new Result(
                        lowerWaterPreservingBed(current, commonHead, minY),
                        Change.HIGH_HEAD_SUPPRESSED);
            }
        }

        boolean canFillDryCenter = infill && !current.water() && !rawWater[center];
        boolean centerAtOrBelowNeighborWater =
                sourceY[center] <= commonHead && current.terrainY() <= commonHead;
        boolean roomAboveExistingBed = current.solidTopY() < commonHead;
        boolean supportedInfill = canFillDryCenter && supportedNeighborWaterLevel;
        if (supportedInfill && centerAtOrBelowNeighborWater && roomAboveExistingBed) {
            // RIVER is the local-height fallback, not geographic river identity.
            return new Result(
                    new Column(
                            WaterBodyKind.RIVER,
                            current.terrainY(),
                            commonHead,
                            current.solidTopY()),
                    Change.WATER_INFILLED);
        }
        return unchanged;
    }

    /** Keep the existing bed; a lower water level must fit above it. */
    static Column lowerWaterPreservingBed(Column current, int lowerHead, int noWaterSurfaceY) {
        boolean lowerHeadAboveBed = current.solidTopY() < lowerHead;
        if (!lowerHeadAboveBed) {
            return new Column(
                    WaterBodyKind.NONE, current.terrainY(), noWaterSurfaceY, current.solidTopY());
        }
        return new Column(current.kind(), current.terrainY(), lowerHead, current.solidTopY());
    }

    private static boolean validLayout(
            boolean[] inBounds,
            boolean[] available,
            boolean[] knownPixel,
            int[] sourceY,
            boolean[] ocean,
            boolean[] rawWater,
            int stride,
            int x,
            int z) {
        boolean missingTerrainData = inBounds == null || available == null || sourceY == null;
        boolean missingWaterData = knownPixel == null || ocean == null || rawWater == null;
        if (missingTerrainData || missingWaterData || stride <= 0) {
            return false;
        }
        boolean completeRows = sourceY.length % stride == 0;
        if (!completeRows) {
            return false;
        }
        int size = sourceY.length;
        boolean matchingTerrainPlaneSizes = inBounds.length == size && available.length == size;
        boolean matchingWaterPlaneSizes =
                knownPixel.length == size && ocean.length == size && rawWater.length == size;
        boolean matchingPlaneSizes = matchingTerrainPlaneSizes && matchingWaterPlaneSizes;
        boolean completeXNeighborhood = x > 0 && x < size / stride - 1;
        boolean completeZNeighborhood = z > 0 && z < stride - 1;
        boolean completeNeighborhood = completeXNeighborhood && completeZNeighborhood;
        return matchingPlaneSizes && completeNeighborhood;
    }

    private static boolean inRange(int y, int minY, int maxYExclusive) {
        return y >= minY && y < maxYExclusive;
    }

    private static boolean validHead(int y, int minY, int maxYExclusive) {
        return y > minY && y < maxYExclusive;
    }

    record Column(WaterBodyKind kind, int terrainY, int surfaceY, int solidTopY) {
        Column {
            Objects.requireNonNull(kind, "kind");
        }

        boolean water() {
            return kind != WaterBodyKind.NONE;
        }
    }

    record Result(Column column, Change change) {
        boolean changed() {
            return change != Change.NONE;
        }
    }

    enum Change {
        NONE,
        ISOLATED_WATER_SUPPRESSED,
        HIGH_HEAD_SUPPRESSED,
        WATER_INFILLED,
        PERCHED_WATER_LOWERED,
        PERCHED_WATER_SUPPRESSED,
        ENCLOSED_WATER_RAISED
    }
}
