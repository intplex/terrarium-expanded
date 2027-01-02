package com.github.intplex.earth.terrain;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;

import org.junit.jupiter.api.Test;

import java.util.Arrays;

class InlandWaterPerchedComponentTest {
    private static final int MIN_Y = -64;
    private static final int MAX_Y = 320;

    @Test
    void mixedHeadsOverTheSameLowerBodySuppressWithoutChangingEitherBed() {
        Grid grid = mixed();
        suppressed(grid.at(0, 0), 85, 84);
        suppressed(grid.at(1, 0), 86, 85);
    }

    @Test
    void knownLowerSeasonalDrainAndUnknownHighBankDoNotFeedThePerchedBand() {
        Grid grid = new Grid(true);
        grid.wet(0, 0, 86, 85);
        grid.dry(0, -1, 76, true);
        grid.dry(-1, 0, 84, false);
        suppressed(grid.at(0, 0), 86, 85);
    }

    @Test
    void theSixteenthConnectedDonorCanLieAtTheExistingRadiusSixLimit() {
        Grid grid = oneOutlet();
        grid.wet(-1, 0, 69, 68);
        grid.dry(4, 3, 84, true);
        unchanged(grid.at(0, 0), grid.column(0, 0));
        for (int x = 1; x <= 4; x++) {
            for (int z = 0; z <= 3; z++) {
                grid.dry(x, z, 84, true);
            }
        }
        for (int x = 1; x <= 5; x++) {
            for (int z = 0; z <= 2; z++) {
                grid.wet(x, z, 84, 83);
            }
        }
        unchanged(grid.at(0, 0), grid.column(0, 0));
        grid.wet(6, 2, 84, 83);
        suppressed(grid.at(0, 0), 86, 85);
    }

    @Test
    void oneWetOutletKeepsASpringEvenWhenItsLowerBodyHasSixteenDonors() {
        Grid grid = oneOutlet();
        unchanged(grid.at(0, 0), grid.column(0, 0));
        grid.dry(-1, 0, 76, true);
        unchanged(grid.at(0, 0), grid.column(0, 0));
        grid.wet(-1, 0, 69, 68);
        suppressed(grid.at(0, 0), 86, 85);
    }

    @Test
    void oneLowerWetCellTouchingTwoUpperEdgesStillCountsAsOneContact() {
        Grid grid = new Grid(false);
        for (int x = -3; x <= 0; x++) {
            for (int z = 1; z <= 4; z++) {
                grid.wet(x, z, 84, 83);
            }
        }
        grid.wet(0, 0, 86, 85);
        grid.wet(1, 0, 87, 86);
        grid.wet(1, 1, 86, 85);
        unchanged(grid.at(0, 0), grid.column(0, 0));
        unchanged(grid.at(1, 1), grid.column(1, 1));
    }

    @Test
    void everyUpperMemberNeedsItsOriginalBedAboveTheLowerBody() {
        Grid grid = mixed();
        grid.beds[grid.index(1, 0)] = 83;
        unchanged(grid.at(0, 0), grid.column(0, 0));
        unchanged(grid.at(1, 0), grid.column(1, 0));
    }

    @Test
    void anUpperPeerWithoutRoomBelowItsHeadCannotCertifyTheComponent() {
        Grid grid = mixed();
        grid.beds[grid.index(1, 0)] = 86;
        unchanged(grid.at(0, 0), grid.column(0, 0));
    }

    @Test
    void changedQueryBedsAndInvalidInitialBedLayoutsDisableTheNewBranch() {
        Grid grid = new Grid(true);
        grid.wet(0, 0, 86, 85);
        var changedBed = new InlandWaterRefinement.Column(WaterBodyKind.RIVER, 86, 86, 84);
        unchanged(grid.refine(changedBed, true, grid.beds), changedBed);
        unchanged(grid.refine(grid.column(0, 0), true, new int[2]), grid.column(0, 0));
        unchanged(grid.refine(grid.column(0, 0), true, null), grid.column(0, 0));
    }

    @Test
    void disabledSuppressionLegacyApiAndCompleteLakesRetainTheirColumn() {
        Grid grid = new Grid(true);
        grid.wet(0, 0, 86, 85);
        var original = grid.column(0, 0);
        unchanged(grid.refine(original, false, grid.beds), original);
        unchanged(
                InlandWaterPlateauRefinement.refine(
                        grid.inBounds,
                        grid.available,
                        grid.known,
                        grid.y,
                        grid.ocean,
                        grid.water,
                        grid.stride,
                        grid.center,
                        grid.center,
                        original,
                        true,
                        false,
                        MIN_Y,
                        MAX_Y),
                original);
        var lake = new InlandWaterRefinement.Column(WaterBodyKind.LAKE, 86, 86, 85);
        unchanged(grid.refine(lake, true, grid.beds), lake);
    }

    @Test
    void largerPoolsLongComponentsAndContinuingHigherFeedersRemain() {
        Grid broad = new Grid(true);
        for (int x = 0; x < 3; x++) {
            for (int z = 0; z < 3; z++) {
                broad.wet(x, z, 86, 85);
            }
        }
        unchanged(broad.at(0, 0), broad.column(0, 0));
        Grid longPool = new Grid(true);
        for (int x = 0; x < 6; x++) {
            longPool.wet(x, 0, 86, 85);
        }
        unchanged(longPool.at(0, 0), longPool.column(0, 0));
        Grid feeder = new Grid(true);
        for (int x = 0; x < 10; x++) {
            feeder.wet(x, 0, 86 + x, 85 + x);
        }
        unchanged(feeder.at(0, 0), feeder.column(0, 0));
        unchanged(feeder.at(9, 0), feeder.column(9, 0));
    }

    @Test
    void unknownWetPixelsAndUnknownLowBanksAreNotInferred() {
        Grid wetUnknown = new Grid(true);
        wetUnknown.wet(0, 0, 86, 85);
        wetUnknown.known[wetUnknown.index(0, 1)] = false;
        unchanged(wetUnknown.at(0, 0), wetUnknown.column(0, 0));
        Grid lowUnknown = new Grid(true);
        lowUnknown.wet(0, 0, 86, 85);
        lowUnknown.dry(0, 1, 83, false);
        unchanged(lowUnknown.at(0, 0), lowUnknown.column(0, 0));
    }

    @Test
    void missingUnavailableOceanAndInvalidHeightContactsArePreserved() {
        for (int mode = 0; mode < 4; mode++) {
            Grid grid = new Grid(true);
            grid.wet(0, 0, 86, 85);
            int peer = grid.index(0, 1);
            if (mode == 0) {
                grid.inBounds[peer] = false;
            }
            if (mode == 1) {
                grid.available[peer] = false;
            }
            if (mode == 2) {
                grid.ocean[peer] = true;
            }
            if (mode == 3) {
                grid.y[peer] = MAX_Y;
            }
            unchanged(grid.at(0, 0), grid.column(0, 0));
        }
    }

    @Test
    void disconnectedLowerPondsCannotProvideTheSixteenCellCertificate() {
        Grid grid = new Grid(false);
        grid.wet(0, 0, 86, 85);
        grid.wet(1, 0, 84, 83);
        grid.wet(-1, 0, 69, 68);
        for (int x = 3; x <= 6; x++) {
            for (int z = 1; z <= 4; z++) {
                grid.wet(x, z, 84, 83);
            }
        }
        unchanged(grid.at(0, 0), grid.column(0, 0));
    }

    @Test
    void anEnclosedRawDryPixelThatCanInfillRemainsAnUpperFeeder() {
        Grid grid = new Grid(true);
        for (int x = -1; x <= 1; x++) {
            for (int z = -1; z <= 1; z++) {
                if (x != 0 || z != 0) {
                    grid.wet(x, z, 86, 85);
                }
            }
        }
        grid.dry(0, 0, 84, true);
        var original = grid.column(1, 0);
        var withInfill =
                InlandWaterPlateauRefinement.refine(
                        grid.inBounds,
                        grid.available,
                        grid.known,
                        grid.y,
                        grid.ocean,
                        grid.water,
                        grid.beds,
                        grid.stride,
                        grid.center + 1,
                        grid.center,
                        original,
                        true,
                        true,
                        MIN_Y,
                        MAX_Y);
        unchanged(withInfill, original);
        suppressed(grid.at(1, 0), 86, 85);
        grid.known[grid.index(0, 0)] = false;
        var unknownCenter =
                InlandWaterPlateauRefinement.refine(
                        grid.inBounds,
                        grid.available,
                        grid.known,
                        grid.y,
                        grid.ocean,
                        grid.water,
                        grid.beds,
                        grid.stride,
                        grid.center + 1,
                        grid.center,
                        original,
                        true,
                        true,
                        MIN_Y,
                        MAX_Y);
        suppressed(unknownCenter, 86, 85);
    }

    @Test
    void sourcePlanesAndDecisionsAreStableAcrossQueryOrder() {
        Grid grid = mixed();
        int[] oldY = grid.y.clone(), oldBeds = grid.beds.clone();
        boolean[] oldWater = grid.water.clone(), oldKnown = grid.known.clone();
        var first = grid.at(0, 0);
        var second = grid.at(1, 0);
        assertEquals(second, grid.at(1, 0));
        assertEquals(first, grid.at(0, 0));
        assertArrayEquals(oldY, grid.y);
        assertArrayEquals(oldBeds, grid.beds);
        assertArrayEquals(oldWater, grid.water);
        assertArrayEquals(oldKnown, grid.known);
    }

    private static Grid mixed() {
        Grid grid = new Grid(true);
        grid.wet(0, 0, 85, 84);
        grid.wet(1, 0, 86, 85);
        return grid;
    }

    private static Grid oneOutlet() {
        Grid grid = new Grid(false);
        grid.wet(0, 0, 86, 85);
        for (int x = 1; x <= 4; x++) {
            for (int z = 0; z <= 3; z++) {
                grid.wet(x, z, 84, 83);
            }
        }
        return grid;
    }

    private static void suppressed(InlandWaterRefinement.Result result, int terrain, int bed) {
        assertEquals(InlandWaterRefinement.Change.PERCHED_WATER_SUPPRESSED, result.change());
        assertEquals(
                new InlandWaterRefinement.Column(WaterBodyKind.NONE, terrain, MIN_Y, bed),
                result.column());
    }

    private static void unchanged(
            InlandWaterRefinement.Result result, InlandWaterRefinement.Column original) {
        assertFalse(result.changed());
        assertEquals(original, result.column());
    }

    private static final class Grid {
        final int stride = 44, center = 16;
        final boolean[] inBounds = new boolean[stride * stride];
        final boolean[] available = new boolean[inBounds.length];
        final boolean[] known = new boolean[inBounds.length];
        final boolean[] ocean = new boolean[inBounds.length];
        final boolean[] water = new boolean[inBounds.length];
        final int[] y = new int[inBounds.length], beds = new int[inBounds.length];

        Grid(boolean wetBody) {
            Arrays.fill(inBounds, true);
            Arrays.fill(available, true);
            Arrays.fill(known, true);
            Arrays.fill(y, 84);
            Arrays.fill(beds, wetBody ? 83 : 84);
            Arrays.fill(water, wetBody);
        }

        int index(int x, int z) {
            return (center + x) * stride + center + z;
        }

        void wet(int x, int z, int head, int bed) {
            int i = index(x, z);
            y[i] = head;
            beds[i] = bed;
            water[i] = true;
            known[i] = true;
        }

        void dry(int x, int z, int height, boolean pixelKnown) {
            int i = index(x, z);
            y[i] = height;
            beds[i] = height;
            water[i] = false;
            known[i] = pixelKnown;
        }

        InlandWaterRefinement.Column column(int x, int z) {
            int i = index(x, z);
            return new InlandWaterRefinement.Column(WaterBodyKind.RIVER, y[i], y[i], beds[i]);
        }

        InlandWaterRefinement.Result at(int x, int z) {
            return InlandWaterPlateauRefinement.refine(
                    inBounds,
                    available,
                    known,
                    y,
                    ocean,
                    water,
                    beds,
                    stride,
                    center + x,
                    center + z,
                    column(x, z),
                    true,
                    false,
                    MIN_Y,
                    MAX_Y);
        }

        InlandWaterRefinement.Result refine(
                InlandWaterRefinement.Column column, boolean suppression, int[] initialBeds) {
            return InlandWaterPlateauRefinement.refine(
                    inBounds,
                    available,
                    known,
                    y,
                    ocean,
                    water,
                    initialBeds,
                    stride,
                    center,
                    center,
                    column,
                    suppression,
                    false,
                    MIN_Y,
                    MAX_Y);
        }
    }
}
