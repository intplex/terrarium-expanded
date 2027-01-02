package com.github.intplex.earth.terrain;

import java.util.Arrays;
import java.util.Objects;

/** Optional isolated-column heuristics; this is not an authoritative DEM repair. */
final class TerrainColumnRefinement {
    private TerrainColumnRefinement() {}

    /**
     * Read one immutable post-legacy-cleanup DEM neighborhood. No source arrays are changed, and
     * callers must not feed earlier decisions into later ones. Raw water marks protect one-block
     * freshwater shelves and support isolated ocean-hole correction. Larger peak checks depend on
     * the observed DEM.
     */
    static Result refine(
            boolean[] inBounds,
            int[] terrainY,
            boolean[] sourceOcean,
            boolean[] waterKnown,
            boolean[] rawWater,
            int stride,
            int centerX,
            int centerZ,
            Column current,
            boolean enabled,
            int seaLevel,
            int minY,
            int maxYExclusive) {
        Objects.requireNonNull(current, "current");
        Result unchanged = new Result(current, Change.NONE);
        if (!enabled) {
            return unchanged;
        }
        boolean layoutValid =
                validLayout(
                        inBounds,
                        terrainY,
                        sourceOcean,
                        waterKnown,
                        rawWater,
                        stride,
                        centerX,
                        centerZ);
        if (!layoutValid) {
            return unchanged;
        }
        boolean heightRangeValid = minY < maxYExclusive;
        boolean seaLevelInRange = inRange(seaLevel, minY, maxYExclusive);
        boolean terrainInRange = inRange(current.terrainY(), minY, maxYExclusive);
        if (!heightRangeValid || !seaLevelInRange || !terrainInRange) {
            return unchanged;
        }
        int center = centerX * stride + centerZ;
        // Do not reconstruct a previously clipped column from an older plane.
        boolean matchesTerrainPlane = current.terrainY() == terrainY[center];
        boolean matchesOceanPlane = current.ocean() == sourceOcean[center];
        boolean currentColumnMatchesSource =
                inBounds[center] && matchesTerrainPlane && matchesOceanPlane;
        if (!currentColumnMatchesSource) {
            return unchanged;
        }
        if (current.ocean()
                && (!waterKnown[center] || !rawWater[center] || current.terrainY() >= seaLevel)) {
            return unchanged;
        }

        int[] neighbors = new int[8];
        int count = 0;
        int oceanNeighbors = 0;
        int neighborMax = Integer.MIN_VALUE;
        boolean touchesRawWater = rawWater[center];
        for (int dx = -1; dx <= 1; dx++) {
            for (int dz = -1; dz <= 1; dz++) {
                if (dx == 0 && dz == 0) {
                    continue;
                }
                int index = (centerX + dx) * stride + centerZ + dz;
                if (!inBounds[index] || !inRange(terrainY[index], minY, maxYExclusive)) {
                    return unchanged;
                }
                neighbors[count++] = terrainY[index];
                neighborMax = Math.max(neighborMax, terrainY[index]);
                touchesRawWater |= rawWater[index];
                if (sourceOcean[index]) {
                    if (current.ocean()) {
                        return unchanged;
                    } // An ocean-connected cell cannot be an isolated hole.
                    oceanNeighbors++;
                }
            }
        }
        if (!current.ocean()) {
            int componentCapY =
                    TerrainComponentRefinement.capHeight(
                            inBounds,
                            terrainY,
                            sourceOcean,
                            waterKnown,
                            rawWater,
                            stride,
                            centerX,
                            centerZ,
                            current.terrainY(),
                            minY,
                            maxYExclusive);
            boolean componentPeakLowered = componentCapY < current.terrainY();
            if (componentPeakLowered) {
                boolean isolatedColumnCap = componentCapY == neighborMax;
                Change change =
                        isolatedColumnCap
                                ? Change.POSITIVE_OUTLIER_LOWERED
                                : Change.COMPONENT_OUTLIER_LOWERED;
                return new Result(new Column(componentCapY, false), change);
            }
            long rise = (long) current.terrainY() - neighborMax;
            if (rise <= 0) {
                return unchanged;
            }
            Arrays.sort(neighbors);
            long relief = (long) neighborMax - neighbors[0];
            long middleSixRelief = (long) neighbors[6] - neighbors[1];
            boolean singleBlockPeakOnFlatNeighborhood = rise == 1 && relief <= 1;
            boolean allNeighborsAreLand = oceanNeighbors == 0;
            boolean dryInlandNeighborhood = allNeighborsAreLand && !touchesRawWater;
            if (singleBlockPeakOnFlatNeighborhood && dryInlandNeighborhood) {
                return new Result(new Column(neighborMax, false), Change.SINGLE_BLOCK_PEAK_LOWERED);
            }
            boolean risesAboveLocalSupport = rise >= 4 && rise >= middleSixRelief + 2;
            boolean stableMostlyLandNeighborhood = oceanNeighbors <= 1 && middleSixRelief <= 2;
            boolean existingOutlierSupport = risesAboveLocalSupport && stableMostlyLandNeighborhood;
            int neighborsNearMaximum = 0;
            for (int neighbor : neighbors) {
                boolean nearObservedMaximum = (long) neighborMax - neighbor <= 2;
                if (nearObservedMaximum) {
                    neighborsNearMaximum++;
                }
            }
            boolean tallIsolatedPeak = rise >= 4;
            boolean stableLandSupportDespiteLowOutliers =
                    oceanNeighbors == 0 && neighborsNearMaximum >= 6;
            boolean robustSingletonSupport =
                    tallIsolatedPeak && stableLandSupportDespiteLowOutliers;
            if (existingOutlierSupport || robustSingletonSupport) {
                // The highest observed neighbor anchors the cap. The trimmed
                // middle detects support; it does not authorize a lower cap.
                return new Result(new Column(neighborMax, false), Change.POSITIVE_OUTLIER_LOWERED);
            }
        } else {
            Arrays.sort(neighbors);
            int neighborMin = neighbors[0];
            long middleSixRelief = (long) neighbors[6] - neighbors[1];
            boolean deepDipInStableNeighborhood =
                    (long) current.terrainY() + 4 < neighborMin && middleSixRelief <= 2;
            if (neighborMin < seaLevel || !deepDipInStableNeighborhood) {
                return unchanged;
            }
            boolean hasLandEnclosure =
                    neighborMin > seaLevel
                            || hasSeaLevelLandEnclosure(
                                    inBounds,
                                    sourceOcean,
                                    stride,
                                    centerX,
                                    centerZ,
                                    neighbors,
                                    seaLevel);
            if (hasLandEnclosure) {
                // Never raise above any observed neighbor. Only accepted ocean
                // classification changes; raw source provenance remains raw.
                return new Result(
                        new Column(neighborMin, false), Change.ISOLATED_OCEAN_HOLE_RAISED);
            }
        }
        return unchanged;
    }

    private static boolean hasSeaLevelLandEnclosure(
            boolean[] inBounds,
            boolean[] sourceOcean,
            int stride,
            int x,
            int z,
            int[] neighbors,
            int seaLevel) {
        int aboveSea = 0;
        for (int height : neighbors) {
            if (height > seaLevel) {
                aboveSea++;
            }
        }
        boolean enoughAboveSeaNeighbors = aboveSea >= 4;
        boolean completeRowNeighborhood = x >= 2 && x < inBounds.length / stride - 2;
        boolean completeColumnNeighborhood = z >= 2 && z < stride - 2;
        boolean completeNeighborhood = completeRowNeighborhood && completeColumnNeighborhood;
        if (!enoughAboveSeaNeighbors || !completeNeighborhood) {
            return false;
        }
        // Equality with sea level needs wider raw classification evidence than
        // an upland hole. Do not reclassify a coast or an ocean-connected cluster.
        // Only raw bounds/masks are read in the outer ring, not filtered heights.
        for (int dx = -2; dx <= 2; dx++) {
            for (int dz = -2; dz <= 2; dz++) {
                int index = (x + dx) * stride + z + dz;
                if (!inBounds[index]) {
                    return false;
                }
                boolean isNeighbor = dx != 0 || dz != 0;
                boolean oceanNeighbor = isNeighbor && sourceOcean[index];
                if (oceanNeighbor) {
                    return false;
                }
            }
        }
        return true;
    }

    private static boolean validLayout(
            boolean[] inBounds,
            int[] terrainY,
            boolean[] ocean,
            boolean[] known,
            boolean[] water,
            int stride,
            int x,
            int z) {
        boolean missingTerrainPlane = inBounds == null || terrainY == null || ocean == null;
        boolean missingWaterPlane = known == null || water == null;
        if (missingTerrainPlane || missingWaterPlane || stride <= 0) {
            return false;
        }
        boolean completeRows = terrainY.length % stride == 0;
        if (!completeRows) {
            return false;
        }
        int size = terrainY.length;
        boolean matchingTerrainSizes = inBounds.length == size && ocean.length == size;
        boolean matchingWaterSizes = known.length == size && water.length == size;
        boolean matchingPlaneSizes = matchingTerrainSizes && matchingWaterSizes;
        boolean hasNeighborRows = x > 0 && x < size / stride - 1;
        boolean hasNeighborColumns = z > 0 && z < stride - 1;
        boolean hasCompleteNeighborhood = hasNeighborRows && hasNeighborColumns;
        return matchingPlaneSizes && hasCompleteNeighborhood;
    }

    private static boolean inRange(int y, int minY, int maxYExclusive) {
        return y >= minY && y < maxYExclusive;
    }

    record Column(int terrainY, boolean ocean) {}

    record Result(Column column, Change change) {
        boolean changed() {
            return change != Change.NONE;
        }
    }

    enum Change {
        NONE,
        SINGLE_BLOCK_PEAK_LOWERED,
        COMPONENT_OUTLIER_LOWERED,
        POSITIVE_OUTLIER_LOWERED,
        ISOLATED_OCEAN_HOLE_RAISED
    }
}
