package com.github.intplex.earth.terrain;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;

import org.junit.jupiter.api.Test;

import java.util.Arrays;

class TerrainComponentWetSupportTest {
    private static final int MIN_Y = -64;
    private static final int MAX_Y = 320;

    @Test
    void lowPeaksNeedAPositivelyKnownWetModifiedMember() {
        for (int rise : new int[] {2, 3}) {
            Grid grid = new Grid();
            grid.height(12, 12, 84 + rise);
            assertEquals(84, grid.cap(12, 12));
            grid.wet[grid.index(12, 12)] = false;
            assertEquals(84 + rise, grid.cap(12, 12), "A dry knoll cannot borrow nearby water");
            grid.wet[grid.index(12, 12)] = true;
            grid.known[grid.index(12, 12)] = false;
            assertEquals(
                    84 + rise, grid.cap(12, 12), "An unknown peak is not positive wet evidence");
            assertEquals(
                    84 + rise,
                    TerrainComponentRefinement.capHeight(
                            grid.inBounds,
                            grid.y,
                            grid.ocean,
                            grid.stride,
                            12,
                            12,
                            84 + rise,
                            MIN_Y,
                            MAX_Y),
                    "The existing geometry-only API still preserves small knolls");
        }
    }

    @Test
    void measuredForegroundLowPeakCapsAtTheExistingBank() {
        Grid grid = new Grid();
        grid.height(12, 12, 87);
        grid.height(12, 11, 85);
        grid.height(13, 11, 85);
        grid.height(13, 12, 85);
        grid.height(14, 11, 82);
        grid.height(14, 12, 76);
        grid.height(15, 11, 69);

        assertEquals(85, grid.cap(12, 12));
        assertEquals(85, grid.cap(13, 12), "An existing one-block bank remains ground");
        assertEquals(69, grid.cap(15, 11), "Positive suppression cannot fill a source depression");
    }

    @Test
    void measuredBackgroundComponentPreservesShouldersAndQueryOrder() {
        Grid grid = backgroundPair();
        int[] before = grid.y.clone();
        boolean[] knownBefore = grid.known.clone(), wetBefore = grid.wet.clone();
        assertArrayEquals(
                new int[] {86, 86, 85, 85},
                new int[] {grid.cap(11, 12), grid.cap(11, 13), grid.cap(12, 12), grid.cap(12, 13)});
        assertArrayEquals(
                new int[] {85, 85, 86, 86},
                new int[] {grid.cap(12, 13), grid.cap(12, 12), grid.cap(11, 13), grid.cap(11, 12)});
        assertArrayEquals(before, grid.y);
        assertArrayEquals(knownBefore, grid.known);
        assertArrayEquals(wetBefore, grid.wet);
    }

    @Test
    void wetProtectedShoulderCannotAuthorizeLoweringADryPeak() {
        Grid grid = backgroundPair();
        grid.wet[grid.index(12, 13)] = false;
        grid.water(11, 13);
        assertEquals(88, grid.cap(12, 12));
        assertEquals(88, grid.cap(12, 13));
        assertEquals(86, grid.cap(11, 13));
    }

    @Test
    void exactlySixteenConnectedDonorsMustBeObservedInlandAndAtAmbient() {
        Grid grid = sixteenDonors();
        assertEquals(84, grid.cap(12, 12));
        int donor = grid.index(16, 14);
        grid.known[donor] = false;
        assertEquals(86, grid.cap(12, 12), "Fifteen known cells do not certify the lower body");
        grid.known[donor] = true;
        grid.inBounds[donor] = false;
        assertEquals(86, grid.cap(12, 12));
        grid.inBounds[donor] = true;
        grid.ocean[donor] = true;
        assertEquals(86, grid.cap(12, 12));
        grid.ocean[donor] = false;
        grid.y[donor] = MAX_Y;
        assertEquals(86, grid.cap(12, 12), "An invalid-height observation cannot add support");
    }

    @Test
    void disconnectedWaterAndContinuingLandformsDoNotAuthorizeClipping() {
        Grid pond = new Grid();
        pond.clearWater();
        pond.height(12, 12, 86);
        pond.water(12, 12);
        for (int x = 14; x <= 17; x++) {
            for (int z = 10; z <= 13; z++) {
                pond.water(x, z);
            }
        }
        assertEquals(86, pond.cap(12, 12), "A nearby pond has no direct component contact");
        Grid ridge = new Grid();
        for (int x = 0; x < ridge.stride; x++) {
            ridge.height(x, 12, 86);
        }
        assertEquals(86, ridge.cap(12, 12));
        Grid island = new Grid();
        for (int x = 11; x <= 13; x++) {
            for (int z = 11; z <= 13; z++) {
                island.height(x, z, 87);
            }
        }
        assertEquals(87, island.cap(12, 12));
    }

    @Test
    void oneBlockShelvesAndIncompleteCommonWindowsRemainUnchanged() {
        Grid shelf = new Grid();
        shelf.height(12, 12, 85);
        assertEquals(85, shelf.cap(12, 12));
        Grid edge = new Grid();
        edge.height(5, 12, 86);
        assertEquals(
                86, edge.cap(5, 12), "Every member must observe the complete canonical window");
        Grid completeEdge = new Grid();
        completeEdge.height(6, 12, 86);
        assertEquals(84, completeEdge.cap(6, 12));
    }

    @Test
    void translatedMemberOriginsAndMissingWaterPlanesAreSafe() {
        for (int offset : new int[] {0, 1, 4}) {
            Grid grid = new Grid();
            grid.height(12, 12 + offset, 86);
            assertEquals(84, grid.cap(12, 12 + offset));
            assertEquals(
                    86,
                    TerrainComponentRefinement.capHeight(
                            grid.inBounds,
                            grid.y,
                            grid.ocean,
                            null,
                            grid.wet,
                            grid.stride,
                            12,
                            12 + offset,
                            86,
                            MIN_Y,
                            MAX_Y));
            assertEquals(
                    86,
                    TerrainComponentRefinement.capHeight(
                            grid.inBounds,
                            grid.y,
                            grid.ocean,
                            grid.known,
                            new boolean[2],
                            grid.stride,
                            12,
                            12 + offset,
                            86,
                            MIN_Y,
                            MAX_Y));
        }
    }

    @Test
    void columnCallerUsesWetEvidenceAndHonorsTheFeatureFlag() {
        Grid grid = new Grid();
        grid.height(12, 12, 86);
        TerrainColumnRefinement.Column column = new TerrainColumnRefinement.Column(86, false);
        var enabled =
                TerrainColumnRefinement.refine(
                        grid.inBounds,
                        grid.y,
                        grid.ocean,
                        grid.known,
                        grid.wet,
                        grid.stride,
                        12,
                        12,
                        column,
                        true,
                        63,
                        MIN_Y,
                        MAX_Y);
        assertEquals(84, enabled.column().terrainY());
        var disabled =
                TerrainColumnRefinement.refine(
                        grid.inBounds,
                        grid.y,
                        grid.ocean,
                        grid.known,
                        grid.wet,
                        grid.stride,
                        12,
                        12,
                        column,
                        false,
                        63,
                        MIN_Y,
                        MAX_Y);
        assertEquals(column, disabled.column());
    }

    private static Grid backgroundPair() {
        Grid grid = new Grid();
        grid.clearWater();
        grid.height(11, 12, 86);
        grid.height(11, 13, 86);
        grid.height(12, 12, 88);
        grid.height(12, 13, 88);
        grid.height(12, 11, 85);
        grid.height(12, 14, 85);
        grid.water(12, 13);
        for (int x = 13; x <= 18; x++) {
            for (int z = 8; z <= 18; z++) {
                grid.water(x, z);
            }
        }
        return grid;
    }

    private static Grid sixteenDonors() {
        Grid grid = new Grid();
        grid.clearWater();
        grid.height(12, 12, 86);
        grid.water(12, 12);
        for (int x = 13; x <= 16; x++) {
            for (int z = 11; z <= 14; z++) {
                grid.water(x, z);
            }
        }
        return grid;
    }

    private static final class Grid {
        final int stride = 25;
        final int[] y = new int[stride * stride];
        final boolean[] inBounds = new boolean[y.length], ocean = new boolean[y.length];
        final boolean[] known = new boolean[y.length], wet = new boolean[y.length];

        Grid() {
            Arrays.fill(y, 84);
            Arrays.fill(inBounds, true);
            Arrays.fill(known, true);
            Arrays.fill(wet, true);
        }

        int index(int x, int z) {
            return x * stride + z;
        }

        void height(int x, int z, int height) {
            y[index(x, z)] = height;
        }

        void water(int x, int z) {
            known[index(x, z)] = true;
            wet[index(x, z)] = true;
        }

        void clearWater() {
            Arrays.fill(known, false);
            Arrays.fill(wet, false);
        }

        int cap(int x, int z) {
            return TerrainComponentRefinement.capHeight(
                    inBounds, y, ocean, known, wet, stride, x, z, y[index(x, z)], MIN_Y, MAX_Y);
        }
    }
}
