package com.github.intplex.earth.terrain;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertSame;

import org.junit.jupiter.api.Test;

import java.util.Arrays;

class InlandWaterSuppressionBedPreservationTest {
    private static final int MIN_Y = -64;
    private static final int MAX_Y = 320;

    @Test
    void singletonHeadSuppressionKeepsTheShoreBedInsteadOfExcavatingIt() {
        Grid grid = headGrid();
        var result = grid.pixelAt(4, 4, wet(87, 86), true, false);
        assertEquals(InlandWaterRefinement.Change.HIGH_HEAD_SUPPRESSED, result.change());
        assertEquals(dryBed(87, 86), result.column());
    }

    @Test
    void threeCellPerchedHeadLeavesEveryExistingShoreBedIntact() {
        Grid grid = headGrid();
        int[][] caps = {{4, 4}, {4, 5}, {5, 5}};
        for (int[] point : caps) {
            grid.y[grid.index(point[0], point[1])] = 87;
        }
        int[] heightsBefore = grid.y.clone();
        boolean[] waterBefore = grid.water.clone();
        for (int[] point : caps) {
            var result = grid.plateauAt(point[0], point[1], wet(87, 86), true, false);
            assertEquals(InlandWaterRefinement.Change.PERCHED_WATER_SUPPRESSED, result.change());
            assertEquals(dryBed(87, 86), result.column());
        }
        assertArrayEquals(heightsBefore, grid.y);
        assertArrayEquals(waterBefore, grid.water);
    }

    @Test
    void bothHeadRulesKeepLowerWaterWhenTheExistingBedHasRoom() {
        Grid grid = headGrid();
        var original = wet(87, 84);
        var expected = new InlandWaterRefinement.Column(WaterBodyKind.RIVER, 87, 86, 84);
        assertEquals(expected, grid.pixelAt(4, 4, original, true, false).column());
        assertEquals(expected, grid.plateauAt(4, 4, original, true, false).column());
    }

    @Test
    void disabledFlagsAndResolvedLakesKeepTheExactColumn() {
        Grid grid = headGrid();
        var river = wet(87, 86);
        assertSame(river, grid.pixelAt(4, 4, river, false, false).column());
        assertSame(river, grid.plateauAt(4, 4, river, false, false).column());
        var lake = new InlandWaterRefinement.Column(WaterBodyKind.LAKE, 87, 87, 86);
        assertSame(lake, grid.pixelAt(4, 4, lake, true, true).column());
        assertSame(lake, grid.plateauAt(4, 4, lake, true, true).column());
    }

    @Test
    void suppressingALoneWetPixelDoesNotRestoreSolidAboveItsExistingBed() {
        Grid grid = new Grid(9, 86, false);
        grid.water[grid.index(4, 4)] = true;
        // The accepted terrain may already differ from an older source spike.
        grid.y[grid.index(4, 4)] = 99;
        var result = grid.pixelAt(4, 4, wet(87, 84), true, false);
        assertEquals(InlandWaterRefinement.Change.ISOLATED_WATER_SUPPRESSED, result.change());
        assertEquals(dryBed(87, 84), result.column());
    }

    @Test
    void enclosedPocketInfillStillRaisesWaterWithoutChangingItsBed() {
        Grid grid = new Grid(9, 87, true);
        grid.y[grid.index(4, 4)] = 86;
        var result = grid.plateauAt(4, 4, wet(86, 84), false, true);
        assertEquals(InlandWaterRefinement.Change.ENCLOSED_WATER_RAISED, result.change());
        assertEquals(
                new InlandWaterRefinement.Column(WaterBodyKind.RIVER, 86, 87, 84), result.column());
    }

    @Test
    void overlappingWindowsAgreeAtAShallowChunkBoundary() {
        // World origin X10/Z-5 puts the cap at X15/Z0 beside the chunk plane.
        Grid world = new Grid(11, 86, true);
        world.y[world.index(5, 5)] = 87;
        Grid west = world.window(2, 2, 7);
        Grid east = world.window(3, 2, 7);
        var current = wet(87, 86);
        var westResult = west.plateauAt(3, 3, current, true, false);
        var eastResult = east.plateauAt(2, 3, current, true, false);
        assertEquals(westResult, eastResult);
        assertEquals(dryBed(87, 86), westResult.column());
    }

    @Test
    void sameLevelDryPixelRemainsLandRatherThanBeingExcavatedForInfill() {
        Grid grid = new Grid(9, 86, true);
        grid.water[grid.index(4, 4)] = false;
        var land = dryBed(86, 86);
        var result = grid.pixelAt(4, 4, land, false, true);
        assertSame(land, result.column());
        assertFalse(result.changed());
    }

    @Test
    void lowerDryPixelUsesExistingRoomForInfillAndKeepsItsBed() {
        Grid grid = new Grid(9, 87, true);
        grid.water[grid.index(4, 4)] = false;
        grid.y[grid.index(4, 4)] = 86;
        var result = grid.pixelAt(4, 4, dryBed(86, 86), false, true);
        assertEquals(InlandWaterRefinement.Change.WATER_INFILLED, result.change());
        assertEquals(
                new InlandWaterRefinement.Column(WaterBodyKind.RIVER, 86, 87, 86), result.column());
    }

    private static Grid headGrid() {
        Grid grid = new Grid(9, 86, true);
        grid.y[grid.index(4, 4)] = 87;
        return grid;
    }

    private static InlandWaterRefinement.Column wet(int head, int bed) {
        return new InlandWaterRefinement.Column(WaterBodyKind.RIVER, head, head, bed);
    }

    private static InlandWaterRefinement.Column dryBed(int terrain, int bed) {
        return new InlandWaterRefinement.Column(WaterBodyKind.NONE, terrain, MIN_Y, bed);
    }

    private static final class Grid {
        final int stride;
        final boolean[] bounds;
        final boolean[] available;
        final boolean[] known;
        final boolean[] ocean;
        final boolean[] water;
        final int[] y;

        Grid(int stride, int height, boolean wet) {
            this.stride = stride;
            int cells = stride * stride;
            bounds = new boolean[cells];
            available = new boolean[cells];
            known = new boolean[cells];
            ocean = new boolean[cells];
            water = new boolean[cells];
            y = new int[cells];
            Arrays.fill(bounds, true);
            Arrays.fill(available, true);
            Arrays.fill(known, true);
            Arrays.fill(water, wet);
            Arrays.fill(y, height);
        }

        int index(int x, int z) {
            return x * stride + z;
        }

        InlandWaterRefinement.Result pixelAt(
                int x,
                int z,
                InlandWaterRefinement.Column current,
                boolean suppression,
                boolean infill) {
            return InlandWaterRefinement.refine(
                    bounds,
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

        InlandWaterRefinement.Result plateauAt(
                int x,
                int z,
                InlandWaterRefinement.Column current,
                boolean suppression,
                boolean infill) {
            return InlandWaterPlateauRefinement.refine(
                    bounds,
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

        Grid window(int originX, int originZ, int size) {
            Grid result = new Grid(size, 0, false);
            for (int x = 0; x < size; x++) {
                for (int z = 0; z < size; z++) {
                    int source = index(originX + x, originZ + z);
                    int target = result.index(x, z);
                    result.bounds[target] = bounds[source];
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
