package com.github.intplex.earth.terrain;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertTrue;

import org.junit.jupiter.api.Test;

import java.util.Arrays;

class InlandWaterRefinementTest {
    private static final int MIN_Y = -64;
    private static final int MAX_Y = 320;

    @Test
    void disabledFlagsPreserveTheExactColumnWithoutInspectingSources() {
        var original = wet(64, 63);
        var result =
                InlandWaterRefinement.refine(
                        null, null, null, null, null, null, 0, 0, 0, original, false, false, MIN_Y,
                        MAX_Y);
        assertSame(original, result.column());
        assertFalse(result.changed());
    }

    @Test
    void loneWetPixelIsSuppressedOnlyByItsOwnFlagAndPreservesItsBed() {
        Grid grid = new Grid(5, 63, false);
        grid.water[grid.center()] = true;
        grid.y[grid.center()] = 68; // An earlier terrain rule already removed this spike.
        var original = wet(63, 62);
        unchanged(grid.refine(original, false, true), original);
        var result = grid.refine(original, true, false);
        assertEquals(InlandWaterRefinement.Change.ISOLATED_WATER_SUPPRESSED, result.change());
        assertEquals(
                new InlandWaterRefinement.Column(WaterBodyKind.NONE, 63, MIN_Y, 62),
                result.column());
        assertEquals(result, grid.refine(original, true, true));
    }

    @Test
    void supportedStreamPixelsAreNotRemovedAsIsolatedWater() {
        Grid grid = new Grid(5, 63, false);
        grid.water[grid.center()] = true;
        grid.water[grid.index(2, 3)] = true;
        unchanged(grid.refine(wet(63, 62), true, true), wet(63, 62));
    }

    @Test
    void isolatedHighWaterIsSuppressedWhenTheLowerHeadWouldIntersectItsBed() {
        Grid grid = new Grid(5, 63, true);
        grid.y[grid.center()] = 64;
        var original = wet(64, 63);
        unchanged(grid.refine(original, false, true), original);
        var result = grid.refine(original, true, false);
        assertEquals(InlandWaterRefinement.Change.HIGH_HEAD_SUPPRESSED, result.change());
        assertEquals(
                new InlandWaterRefinement.Column(WaterBodyKind.NONE, 64, MIN_Y, 63),
                result.column());
        assertFalse(result.column().water());
    }

    @Test
    void headCorrectionKeepsAnExistingDeeperBedAndRawTerrain() {
        Grid grid = new Grid(5, 63, true);
        grid.y[grid.center()] = 64;
        var result = grid.refine(wet(64, 57), true, false);
        assertEquals(64, result.column().terrainY());
        assertEquals(57, result.column().solidTopY());
        assertEquals(63, result.column().surfaceY());
    }

    @Test
    void supportedCrestsSlopesLowHeadsAndLargerStepsAreNotFlattened() {
        var original = wet(64, 63);
        Grid crest = new Grid(5, 63, true);
        crest.y[crest.center()] = 64;
        crest.y[crest.index(2, 3)] = 64;
        unchanged(crest.refine(original, true, true), original);
        Grid slope = new Grid(5, 63, true);
        slope.y[slope.center()] = 64;
        slope.y[slope.index(1, 1)] = 62;
        unchanged(slope.refine(original, true, true), original);
        Grid lower = new Grid(5, 65, true);
        lower.y[lower.center()] = 64;
        unchanged(lower.refine(original, true, true), original);
        Grid larger = new Grid(5, 62, true);
        larger.y[larger.center()] = 64;
        unchanged(larger.refine(original, true, true), original);
    }

    @Test
    void completeSmallLakeLevelsArePreservedDespiteLocalSourceHeadDifferences() {
        Grid grid = new Grid(5, 63, true);
        grid.y[grid.center()] = 64;
        var original = new InlandWaterRefinement.Column(WaterBodyKind.LAKE, 64, 64, 63);
        unchanged(grid.refine(original, true, true), original);
    }

    @Test
    void aSingleEnclosedLowerDryPixelIsInfilledOnlyByItsOwnFlag() {
        Grid grid = new Grid(5, 63, true);
        grid.water[grid.center()] = false;
        grid.y[grid.center()] = 62;
        var original = dry(62);
        unchanged(grid.refine(original, true, false), original);
        var result = grid.refine(original, false, true);
        assertEquals(InlandWaterRefinement.Change.WATER_INFILLED, result.change());
        assertEquals(
                new InlandWaterRefinement.Column(WaterBodyKind.RIVER, 62, 63, 62), result.column());
        assertEquals(result, grid.refine(original, true, true));
    }

    @Test
    void infillPreservesLowerTerrainAndDoesNotCutRaisedIslands() {
        Grid lower = new Grid(5, 63, true);
        lower.water[lower.center()] = false;
        lower.y[lower.center()] = 61;
        assertEquals(
                new InlandWaterRefinement.Column(WaterBodyKind.RIVER, 61, 63, 61),
                lower.refine(dry(61), false, true).column());
        Grid island = new Grid(5, 63, true);
        island.water[island.center()] = false;
        island.y[island.center()] = 64;
        unchanged(island.refine(dry(64), true, true), dry(64));
    }

    @Test
    void shorelineMultiCellGapsAndUnequalHeadsAreNotInfilled() {
        var original = dry(63);
        Grid shore = new Grid(5, 63, true);
        shore.water[shore.center()] = false;
        shore.water[shore.index(2, 3)] = false;
        unchanged(shore.refine(original, true, true), original);
        Grid uneven = new Grid(5, 63, true);
        uneven.water[uneven.center()] = false;
        uneven.y[uneven.index(1, 1)] = 64;
        unchanged(uneven.refine(original, true, true), original);
    }

    @Test
    void availableTileWithUnknownPixelCannotBeUsedAsDryBankOrInfillEvidence() {
        for (boolean wetCenter : new boolean[] {false, true}) {
            Grid grid = new Grid(5, 63, !wetCenter);
            grid.water[grid.center()] = wetCenter;
            grid.known[grid.index(1, 1)] = false;
            assertTrue(grid.available[grid.index(1, 1)]);
            var original = wetCenter ? wet(63, 62) : dry(63);
            unchanged(grid.refine(original, true, true), original);
        }
    }

    @Test
    void missingOutsideOceanAndInvalidHeightObservationsPreventCorrections() {
        for (int invalid = 0; invalid < 5; invalid++) {
            for (boolean wetCenter : new boolean[] {false, true}) {
                Grid grid = new Grid(5, 63, !wetCenter);
                grid.water[grid.center()] = wetCenter;
                int bad = grid.index(1, 1);
                switch (invalid) {
                    case 0 -> grid.available[bad] = false;
                    case 1 -> grid.inBounds[bad] = false;
                    case 2 -> grid.ocean[bad] = true;
                    case 3 -> grid.y[bad] = MIN_Y - 1;
                    default -> grid.y[bad] = MAX_Y;
                }
                var original = wetCenter ? wet(63, 62) : dry(63);
                unchanged(grid.refine(original, true, true), original);
            }
        }
    }

    @Test
    void windowEdgesMalformedLayoutsAndBuildLimitsDoNotGuess() {
        Grid grid = new Grid(5, 63, true);
        grid.water[grid.center()] = false;
        var original = dry(63);
        unchanged(
                InlandWaterRefinement.refine(
                        grid.inBounds,
                        grid.available,
                        grid.known,
                        grid.y,
                        grid.ocean,
                        grid.water,
                        5,
                        0,
                        2,
                        original,
                        true,
                        true,
                        MIN_Y,
                        MAX_Y),
                original);
        unchanged(
                InlandWaterRefinement.refine(
                        grid.inBounds,
                        grid.available,
                        grid.known,
                        grid.y,
                        grid.ocean,
                        grid.water,
                        6,
                        2,
                        2,
                        original,
                        true,
                        true,
                        MIN_Y,
                        MAX_Y),
                original);
        unchanged(
                InlandWaterRefinement.refine(
                        grid.inBounds,
                        grid.available,
                        grid.known,
                        grid.y,
                        grid.ocean,
                        grid.water,
                        5,
                        2,
                        2,
                        original,
                        true,
                        true,
                        MAX_Y,
                        MIN_Y),
                original);
        Grid minimum = new Grid(5, MIN_Y, true);
        minimum.water[minimum.center()] = false;
        unchanged(minimum.refine(dry(MIN_Y), true, true), dry(MIN_Y));
    }

    @Test
    void immutableSourcesMakeOppositeEvaluationOrdersIdentical() {
        Grid grid = new Grid(7, 63, true);
        grid.water[grid.index(2, 2)] = false;
        grid.water[grid.index(2, 3)] = false;
        grid.y[grid.index(4, 4)] = 64;
        boolean[] bounds = grid.inBounds.clone(),
                available = grid.available.clone(),
                known = grid.known.clone();
        boolean[] ocean = grid.ocean.clone(), water = grid.water.clone();
        int[] y = grid.y.clone();
        var ascending = decisions(grid, false);
        assertArrayEquals(ascending, decisions(grid, true));
        assertEquals(dry(63), ascending[grid.index(2, 2)]);
        assertEquals(dry(63), ascending[grid.index(2, 3)]);
        assertEquals(
                new InlandWaterRefinement.Column(WaterBodyKind.NONE, 64, MIN_Y, 63),
                ascending[grid.index(4, 4)]);
        assertArrayEquals(bounds, grid.inBounds);
        assertArrayEquals(available, grid.available);
        assertArrayEquals(known, grid.known);
        assertArrayEquals(y, grid.y);
        assertArrayEquals(ocean, grid.ocean);
        assertArrayEquals(water, grid.water);
    }

    @Test
    void overlappingWindowsGiveTheSameBoundaryColumnDecision() {
        Grid world = new Grid(9, 63, true);
        world.y[world.index(4, 4)] = 64;
        var original = wet(64, 63);
        var left = world.window(2, 2, 5).refineAt(2, 2, original, true, true);
        var right = world.window(3, 3, 5).refineAt(1, 1, original, true, true);
        assertEquals(left, right);
        assertEquals(InlandWaterRefinement.Change.HIGH_HEAD_SUPPRESSED, left.change());
    }

    private static InlandWaterRefinement.Column[] decisions(Grid grid, boolean reverse) {
        var result = new InlandWaterRefinement.Column[grid.y.length];
        int start = reverse ? grid.y.length - 1 : 0;
        int end = reverse ? -1 : grid.y.length;
        for (int i = start; i != end; i += reverse ? -1 : 1) {
            var original = grid.water[i] ? wet(grid.y[i], grid.y[i] - 1) : dry(grid.y[i]);
            result[i] =
                    grid.refineAt(i / grid.stride, i % grid.stride, original, true, true).column();
        }
        return result;
    }

    private static InlandWaterRefinement.Column wet(int head, int bed) {
        return new InlandWaterRefinement.Column(WaterBodyKind.RIVER, head, head, bed);
    }

    private static InlandWaterRefinement.Column dry(int y) {
        return new InlandWaterRefinement.Column(WaterBodyKind.NONE, y, MIN_Y, y);
    }

    private static void unchanged(
            InlandWaterRefinement.Result result, InlandWaterRefinement.Column original) {
        assertEquals(original, result.column());
        assertEquals(InlandWaterRefinement.Change.NONE, result.change());
    }

    private static final class Grid {
        final int stride;
        final boolean[] inBounds, available, known, ocean, water;
        final int[] y;

        Grid(int size, int head, boolean wet) {
            stride = size;
            inBounds = new boolean[size * size];
            available = new boolean[size * size];
            known = new boolean[size * size];
            ocean = new boolean[size * size];
            water = new boolean[size * size];
            y = new int[size * size];
            Arrays.fill(inBounds, true);
            Arrays.fill(available, true);
            Arrays.fill(known, true);
            Arrays.fill(water, wet);
            Arrays.fill(y, head);
        }

        int index(int x, int z) {
            return x * stride + z;
        }

        int center() {
            return index(stride / 2, stride / 2);
        }

        InlandWaterRefinement.Result refine(
                InlandWaterRefinement.Column current, boolean suppression, boolean infill) {
            return refineAt(stride / 2, stride / 2, current, suppression, infill);
        }

        InlandWaterRefinement.Result refineAt(
                int x,
                int z,
                InlandWaterRefinement.Column current,
                boolean suppression,
                boolean infill) {
            return InlandWaterRefinement.refine(
                    inBounds,
                    available,
                    known,
                    y,
                    ocean,
                    water,
                    stride,
                    x,
                    z,
                    current,
                    suppression,
                    infill,
                    MIN_Y,
                    MAX_Y);
        }

        Grid window(int startX, int startZ, int size) {
            Grid result = new Grid(size, 0, false);
            for (int x = 0; x < size; x++) {
                for (int z = 0; z < size; z++) {
                    int source = index(startX + x, startZ + z), target = result.index(x, z);
                    result.inBounds[target] = inBounds[source];
                    result.available[target] = available[source];
                    result.known[target] = known[source];
                    result.ocean[target] = ocean[source];
                    result.water[target] = water[source];
                    result.y[target] = y[source];
                }
            }
            return result;
        }
    }
}
