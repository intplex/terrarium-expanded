package com.github.intplex.earth.terrain;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import org.junit.jupiter.api.Test;

import java.util.Arrays;

class InlandWaterInteriorTest {
    @Test
    void fullObservedDiamondCertifiesInteriorWithoutCompleteLakeComponent() {
        Grid grid = new Grid(9);
        assertTrue(grid.interior(4, 4));
        assertEquals(41, grid.wetDiamondCount());
        // Corners outside the certificate diamond do not affect it.
        grid.water[0] = false;
        assertTrue(grid.interior(4, 4));
    }

    @Test
    void missingDryOceanAndOutsideObservationsCannotCertifyWaterInterior() {
        for (int missingKind = 0; missingKind < 4; missingKind++) {
            Grid grid = new Grid(9);
            int outerObservation = 4;
            switch (missingKind) {
                case 0 -> grid.available[outerObservation] = false;
                case 1 -> grid.water[outerObservation] = false;
                case 2 -> grid.ocean[outerObservation] = true;
                default -> grid.inBounds[outerObservation] = false;
            }
            assertFalse(grid.interior(4, 4));
        }
        assertFalse(
                new Grid(9).interior(3, 4), "A sampling-window edge is not a known wet neighbor");
    }

    @Test
    void sourceHeadSpreadIsMeasuredBeforeTerrainOrLakeSmoothing() {
        Grid grid = new Grid(9);
        grid.heads[4] = 92;
        assertTrue(grid.interior(4, 4));
        grid.heads[4] = 93;
        assertFalse(grid.interior(4, 4));
    }

    @Test
    void finlandSourceLakeCaveMouthRemainsUncertifiedWithThirtyFourWetNeighbors() {
        Grid grid =
                fromRows(
                        "111111100",
                        "111111100",
                        "111111100",
                        "111111100",
                        "111111100",
                        "111111100",
                        "001111110",
                        "001100000",
                        "000000000");
        assertEquals(34, grid.wetDiamondCount());
        assertTrue(grid.water[4 * 9 + 4]);
        assertFalse(grid.interior(4, 4));
    }

    @Test
    void finlandDrylandCavityRemainsUncertifiedWithOnlyThreeWetNeighbors() {
        Grid grid =
                fromRows(
                        "001111000",
                        "000011100",
                        "000000000",
                        "000000000",
                        "000000000",
                        "000000000",
                        "000000000",
                        "000000000",
                        "000000100");
        assertEquals(3, grid.wetDiamondCount());
        assertFalse(grid.water[4 * 9 + 4]);
        assertFalse(grid.interior(4, 4));
    }

    private static Grid fromRows(String... rows) {
        Grid grid = new Grid(rows.length);
        for (int x = 0; x < rows.length; x++) {
            for (int z = 0; z < rows.length; z++) {
                grid.water[x * rows.length + z] = rows[x].charAt(z) == '1';
            }
        }
        return grid;
    }

    private static final class Grid {
        private final int stride;
        private final boolean[] inBounds;
        private final boolean[] available;
        private final int[] heads;
        private final boolean[] ocean;
        private final boolean[] water;

        private Grid(int stride) {
            this.stride = stride;
            int size = stride * stride;
            inBounds = new boolean[size];
            available = new boolean[size];
            heads = new int[size];
            ocean = new boolean[size];
            water = new boolean[size];
            Arrays.fill(inBounds, true);
            Arrays.fill(available, true);
            Arrays.fill(heads, 90);
            Arrays.fill(water, true);
        }

        private boolean interior(int x, int z) {
            return InlandWaterAnalysis.isInlandWaterInteriorFlat(
                    inBounds, available, heads, ocean, water, stride, x, z);
        }

        private int wetDiamondCount() {
            int result = 0;
            for (int dx = -4; dx <= 4; dx++) {
                for (int dz = -4; dz <= 4; dz++) {
                    if (Math.abs(dx) + Math.abs(dz) <= 4 && water[(4 + dx) * stride + 4 + dz]) {
                        result++;
                    }
                }
            }
            return result;
        }
    }
}
