package com.github.intplex.earth.terrain;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;

import org.junit.jupiter.api.Test;

import java.util.Arrays;
import java.util.HashSet;
import java.util.Set;

class TerrainComponentRefinementTest {
    private static final int MIN_Y = -64;
    private static final int MAX_Y = 320;

    @Test
    void measuredMixedHeightPairSharesTheObservedPerimeterCap() {
        Grid grid = tallPair();
        assertEquals(84, grid.cap(9, 9));
        assertEquals(84, grid.cap(10, 9));
        assertEquals(
                79, grid.cap(10, 8), "A low source anomaly is not filled by positive suppression");
        assertEquals(84, grid.cap(10, 10));
    }

    @Test
    void measuredClusterCapsItsTallMemberAndThreeBlockShoulderTogether() {
        Grid grid = new Grid(19, 84);
        grid.height(9, 9, 90);
        grid.height(8, 8, 87);
        grid.height(7, 9, 85);
        grid.height(8, 9, 80);
        grid.height(9, 8, 76);
        assertEquals(85, grid.cap(9, 9));
        assertEquals(85, grid.cap(8, 8));
        assertEquals(85, grid.cap(7, 9), "The observed maximum bank remains ground");
    }

    @Test
    void anExactLowerAmbientLetsAOneBlockShoulderParticipateWithoutBeingLowered() {
        Grid grid = new Grid(19, 84);
        grid.height(9, 9, 90);
        grid.height(9, 8, 86);
        grid.height(8, 8, 85);
        assertEquals(85, grid.cap(9, 9));
        assertEquals(
                86, grid.cap(9, 8), "The component path cannot remove a one-block shore shelf");
    }

    @Test
    void measuredZoomNineClusterKeepsItsOneBlockShoulderInEveryQueryOrder() {
        Grid grid = new Grid(21, 84);
        grid.height(9, 9, 90);
        grid.height(10, 8, 87);
        grid.height(11, 7, 86);
        grid.height(8, 10, 85);
        grid.height(9, 10, 66);
        grid.height(9, 8, 82);
        int[] forward = {grid.cap(9, 9), grid.cap(10, 8), grid.cap(11, 7)};
        int[] backward = {grid.cap(11, 7), grid.cap(10, 8), grid.cap(9, 9)};
        assertArrayEquals(new int[] {85, 85, 86}, forward);
        assertArrayEquals(new int[] {86, 85, 85}, backward);
        assertEquals(
                85,
                grid.cap(8, 10),
                "A bank one block above the ambient is never a component member");
    }

    @Test
    void smallKnollsWithoutATallMemberArePreserved() {
        for (int rise : new int[] {1, 2, 3}) {
            Grid grid = new Grid(19, 84);
            grid.height(9, 9, 84 + rise);
            assertEquals(84 + rise, grid.cap(9, 9));
        }
    }

    @Test
    void aPeakNeedsThirteenLowerObservationsInTheFiveByFiveMedianWindow() {
        Grid grid = new Grid(9, 95);
        grid.rectangle(3, 3, 5, 5, 84);
        grid.height(4, 4, 95);
        grid.rectangle(2, 2, 2, 5, 84);
        assertEquals(95, grid.cap(4, 4), "Twelve low observations leave the median at the peak");
        grid.height(2, 6, 84);
        assertEquals(
                84,
                grid.cap(4, 4),
                "Thirteen low observations put the median at the stable perimeter");
        grid.inBounds[grid.index(6, 6)] = false;
        assertEquals(95, grid.cap(4, 4), "A majority cannot substitute for complete observations");
    }

    @Test
    void eightCellIslandsFitTheLimitAndNineCellIslandsRemainWhole() {
        Grid eight = new Grid(21, 84);
        eight.rectangle(8, 8, 9, 11, 95);
        for (int x = 8; x <= 9; x++) {
            for (int z = 8; z <= 11; z++) {
                assertEquals(84, eight.cap(x, z));
            }
        }
        Grid nine = new Grid(21, 84);
        nine.rectangle(8, 8, 10, 10, 95);
        for (int x = 8; x <= 10; x++) {
            for (int z = 8; z <= 10; z++) {
                assertEquals(95, nine.cap(x, z));
            }
        }
    }

    @Test
    void longComponentsAndContinuingRidgesCannotBeClippedToAWindow() {
        Grid longIsland = new Grid(25, 84);
        longIsland.rectangle(8, 12, 13, 12, 95);
        for (int x = 8; x <= 13; x++) {
            assertEquals(95, longIsland.cap(x, 12));
        }
        Grid ridge = new Grid(25, 84);
        ridge.rectangle(0, 12, 24, 12, 95);
        assertEquals(95, ridge.cap(12, 12));
    }

    @Test
    void smoothInclinesAndRidgesKeepTheirSupportedHeights() {
        Grid incline = new Grid(21, 84);
        Grid ridge = new Grid(21, 84);
        for (int x = 0; x < 21; x++) {
            for (int z = 0; z < 21; z++) {
                incline.height(x, z, 84 + x / 3);
                ridge.height(x, z, 84 + Math.max(0, 6 - Math.abs(z - 10)));
            }
        }
        for (int x = 4; x <= 16; x++) {
            assertEquals(incline.y[incline.index(x, 10)], incline.cap(x, 10));
            assertEquals(90, ridge.cap(x, 10));
        }
    }

    @Test
    void fullPerimeterAndNonOceanObservationsAreRequired() {
        for (boolean missing : new boolean[] {false, true}) {
            Grid grid = tallPair();
            if (missing) {
                grid.inBounds[grid.index(11, 9)] = false;
            } else {
                grid.ocean[grid.index(11, 9)] = true;
            }
            assertEquals(89, grid.cap(9, 9));
            assertEquals(95, grid.cap(10, 9));
        }
    }

    @Test
    void anUnobservedFarMemberMedianPreventsEveryMemberFromChanging() {
        Grid grid = new Grid(25, 84);
        grid.rectangle(8, 12, 12, 12, 95);
        assertEquals(6, TerrainComponentRefinement.OBSERVATION_RADIUS);
        assertEquals(
                84,
                grid.cap(8, 12),
                "The farthest member needs a median observation six cells from the query");
        grid.inBounds[grid.index(14, 12)] = false;
        assertEquals(95, grid.cap(8, 12));
        assertEquals(95, grid.cap(12, 12));
    }

    @Test
    void mismatchedAmbientAtAFarMemberCannotGivePartialComponentEdits() {
        Grid grid = new Grid(25, 84);
        grid.rectangle(8, 12, 12, 12, 95);
        Set<Integer> membersAndPerimeter = new HashSet<>();
        for (int x = 8; x <= 12; x++) {
            for (int dx = -1; dx <= 1; dx++) {
                for (int dz = -1; dz <= 1; dz++) {
                    membersAndPerimeter.add(grid.index(x + dx, 12 + dz));
                }
            }
        }
        for (int x = 10; x <= 14; x++) {
            for (int z = 10; z <= 14; z++) {
                if (!membersAndPerimeter.contains(grid.index(x, z))) {
                    grid.height(x, z, 82);
                }
            }
        }
        assertEquals(95, grid.cap(8, 12));
        assertEquals(95, grid.cap(12, 12));
    }

    @Test
    void aStableMajorityToleratesTwoLowPixelsButNotARoughPerimeter() {
        Grid twoLow = new Grid(19, 84);
        twoLow.height(9, 9, 95);
        twoLow.height(8, 8, 70);
        twoLow.height(8, 9, 70);
        assertEquals(84, twoLow.cap(9, 9));
        twoLow.height(8, 10, 70);
        assertEquals(95, twoLow.cap(9, 9));
    }

    @Test
    void invalidLayoutsRangesAndStaleColumnsArePreserved() {
        assertEquals(
                95,
                TerrainComponentRefinement.capHeight(null, null, null, 0, 0, 0, 95, MIN_Y, MAX_Y));
        Grid grid = tallPair();
        assertEquals(
                94,
                TerrainComponentRefinement.capHeight(
                        grid.inBounds, grid.y, grid.ocean, grid.stride, 10, 9, 94, MIN_Y, MAX_Y));
        assertEquals(
                95,
                TerrainComponentRefinement.capHeight(
                        grid.inBounds,
                        grid.y,
                        grid.ocean,
                        grid.stride + 1,
                        10,
                        9,
                        95,
                        MIN_Y,
                        MAX_Y));
        assertEquals(
                95,
                TerrainComponentRefinement.capHeight(
                        grid.inBounds,
                        grid.y,
                        new boolean[2],
                        grid.stride,
                        10,
                        9,
                        95,
                        MIN_Y,
                        MAX_Y));
        assertEquals(
                95,
                TerrainComponentRefinement.capHeight(
                        grid.inBounds, grid.y, grid.ocean, grid.stride, 10, 9, 95, 95, 95));
        grid.height(0, 9, 95);
        assertEquals(95, grid.cap(0, 9));
    }

    @Test
    void decisionsAgreeAcrossOrdersAndWindowOffsetsWithoutMutatingInputs() {
        Grid grid = tallPair();
        int[] oldHeights = grid.y.clone();
        boolean[] oldBounds = grid.inBounds.clone();
        boolean[] oldOcean = grid.ocean.clone();
        int[] forward = {grid.cap(9, 9), grid.cap(10, 9)};
        int[] backward = {grid.cap(10, 9), grid.cap(9, 9)};
        assertArrayEquals(new int[] {84, 84}, forward);
        assertArrayEquals(forward, backward);
        Grid shifted = grid.window(2, 2, 17);
        assertEquals(grid.cap(9, 9), shifted.cap(7, 7));
        assertEquals(grid.cap(10, 9), shifted.cap(8, 7));
        assertArrayEquals(oldHeights, grid.y);
        assertArrayEquals(oldBounds, grid.inBounds);
        assertArrayEquals(oldOcean, grid.ocean);
    }

    private static Grid tallPair() {
        Grid grid = new Grid(21, 84);
        grid.height(9, 9, 89);
        grid.height(10, 9, 95);
        grid.height(9, 8, 81);
        grid.height(10, 8, 79);
        return grid;
    }

    private static final class Grid {
        final int stride;
        final int[] y;
        final boolean[] inBounds, ocean;

        Grid(int size, int height) {
            stride = size;
            y = new int[size * size];
            inBounds = new boolean[size * size];
            ocean = new boolean[size * size];
            Arrays.fill(y, height);
            Arrays.fill(inBounds, true);
        }

        int index(int x, int z) {
            return x * stride + z;
        }

        void height(int x, int z, int height) {
            y[index(x, z)] = height;
        }

        int cap(int x, int z) {
            return TerrainComponentRefinement.capHeight(
                    inBounds, y, ocean, stride, x, z, y[index(x, z)], MIN_Y, MAX_Y);
        }

        void rectangle(int minX, int minZ, int maxX, int maxZ, int height) {
            for (int x = minX; x <= maxX; x++) {
                for (int z = minZ; z <= maxZ; z++) {
                    height(x, z, height);
                }
            }
        }

        Grid window(int startX, int startZ, int size) {
            Grid result = new Grid(size, 0);
            for (int x = 0; x < size; x++) {
                for (int z = 0; z < size; z++) {
                    int source = index(startX + x, startZ + z);
                    int target = result.index(x, z);
                    result.y[target] = y[source];
                    result.inBounds[target] = inBounds[source];
                    result.ocean[target] = ocean[source];
                }
            }
            return result;
        }
    }
}
