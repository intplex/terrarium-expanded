package com.github.intplex.earth.terrain;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertSame;

import org.junit.jupiter.api.Test;

import java.util.Arrays;

class InlandWaterPlateauRefinementTest {
    private static final int MIN_Y = -64;
    private static final int MAX_Y = 320;

    @Test
    void disabledOptionsReadNoSourcesAndPreserveTheExactColumn() {
        var original = wet(64, 63);
        var result =
                InlandWaterPlateauRefinement.refine(
                        null, null, null, null, null, null, 0, 0, 0, original, false, false, MIN_Y,
                        MAX_Y);
        assertSame(original, result.column());
        assertFalse(result.changed());
    }

    @Test
    void threeCellHud2CapSuppressesUpperWaterWithoutExcavatingItsShoreBed() {
        Grid grid = cap();
        grid.wet(0, -1, 64);
        grid.wet(1, -1, 64);
        grid.dry(0, -2, 63, true); // Real two-month bank at the resulting level.
        var result = grid.refine(wet(64, 63), true, false);
        shallowSuppressed(result);
    }

    @Test
    void singletonHud3LipAllowsUnknownModeledBanksAtTheResultingLevel() {
        Grid grid = cap();
        grid.dry(-1, 0, 64, false);
        grid.dry(0, -1, 64, false);
        grid.dry(0, 1, 63, false);
        shallowSuppressed(grid.refine(wet(64, 63), true, false));
        grid.known[grid.index(1, 0)] = false;
        unchanged(grid.refine(wet(64, 63), true, false), wet(64, 63));
    }

    @Test
    void sixCellHud4CapKeepsItsBedWhileTheCircledPocketIsNotRaisedFromThatDonor() {
        Grid grid = cap();
        for (int[] p : new int[][] {{0, -1}, {0, 1}, {0, 2}, {0, 3}, {1, 1}}) {
            grid.wet(p[0], p[1], 64);
        }
        grid.wet(-1, 0, 63); // The repaired isolated negative source pixel.
        grid.wet(-2, 0, 63); // The user's circled pocket.
        for (int[] p : new int[][] {{0, -1}, {0, 0}, {0, 1}, {0, 2}, {0, 3}, {1, 1}}) {
            shallowSuppressed(grid.at(p[0], p[1], wet(64, 63), true, true));
        }
        unchanged(grid.at(-2, 0, wet(63, 62), true, true), wet(63, 62));
    }

    @Test
    void banksBelowTheResultingHeadCannotCertifyContainment() {
        for (boolean known : new boolean[] {false, true}) {
            Grid grid = cap();
            grid.dry(-1, 0, 62, known);
            unchanged(grid.refine(wet(64, 63), true, false), wet(64, 63));
        }
    }

    @Test
    void unavailableBanksOrWetSupportPreventACompleteDecision() {
        for (int[] p : new int[][] {{-1, 0}, {1, 0}, {0, 0}}) {
            Grid grid = cap();
            grid.available[grid.index(p[0], p[1])] = false;
            unchanged(grid.refine(wet(64, 63), true, true), wet(64, 63));
        }
    }

    @Test
    void oceanCentersWetContactsAndDryBanksArePreserved() {
        for (int[] p : new int[][] {{0, 0}, {1, 0}, {-1, 0}}) {
            Grid grid = cap();
            grid.ocean[grid.index(p[0], p[1])] = true;
            unchanged(grid.refine(wet(64, 63), true, true), wet(64, 63));
        }
    }

    @Test
    void lakesInferredDryCentersAndUnknownWetPixelsArePreserved() {
        Grid grid = cap();
        var lake = new InlandWaterRefinement.Column(WaterBodyKind.LAKE, 64, 64, 63);
        unchanged(grid.refine(lake, true, true), lake);
        grid.known[grid.index(0, 0)] = false;
        unchanged(grid.refine(wet(64, 63), true, true), wet(64, 63));
        grid.known[grid.index(0, 0)] = true;
        grid.water[grid.index(0, 0)] = false;
        unchanged(grid.refine(wet(64, 63), true, true), wet(64, 63));
    }

    @Test
    void dryColumnsStaleTerrainAndAlreadyChangedHeadsCannotBeEditedAgain() {
        Grid grid = cap();
        var dry = new InlandWaterRefinement.Column(WaterBodyKind.NONE, 64, MIN_Y, 64);
        unchanged(grid.refine(dry, true, true), dry);
        var alreadyLowered = new InlandWaterRefinement.Column(WaterBodyKind.RIVER, 64, 63, 62);
        unchanged(grid.refine(alreadyLowered, true, true), alreadyLowered);
        var stale = new InlandWaterRefinement.Column(WaterBodyKind.RIVER, 65, 64, 63);
        unchanged(grid.refine(stale, true, true), stale);
    }

    @Test
    void nineCellCapsAndSixBlockSpansArePreserved() {
        Grid broad = cap();
        broad.rectangle(-1, -1, 1, 1, 64);
        unchanged(broad.refine(wet(64, 63), true, false), wet(64, 63));
        Grid longCap = cap();
        longCap.rectangle(0, 0, 5, 0, 64);
        unchanged(longCap.refine(wet(64, 63), true, false), wet(64, 63));
    }

    @Test
    void higherFeedersAndMixedLowerOutletsKeepTheirGradient() {
        Grid higher = cap();
        higher.wet(-1, 0, 65);
        unchanged(higher.refine(wet(64, 63), true, false), wet(64, 63));
        Grid mixed = cap();
        mixed.wet(0, 1, 62);
        unchanged(mixed.refine(wet(64, 63), true, false), wet(64, 63));
    }

    @Test
    void smallEnclosedPondsWithoutLowerWaterContactsArePreserved() {
        Grid grid = new Grid(40, 12, 12, 64);
        grid.wet(0, 0, 64);
        grid.wet(1, 0, 64);
        grid.wet(0, 1, 64);
        unchanged(grid.refine(wet(64, 63), true, true), wet(64, 63));
    }

    @Test
    void loweringRequiresEightConnectedLocalLowerCells() {
        Grid grid = smallSupportCap();
        grid.dry(1, 2, 64, true);
        unchanged(grid.refine(wet(64, 63), true, false), wet(64, 63));
        grid.wet(1, 2, 63);
        shallowSuppressed(grid.refine(wet(64, 63), true, false));
    }

    @Test
    void fiveCellCapsNeedAtLeastTenConnectedLowerCells() {
        Grid grid = smallSupportCap();
        for (int[] p : new int[][] {{0, -1}, {0, 1}, {-1, 0}, {-1, -1}}) {
            grid.wet(p[0], p[1], 64);
        }
        unchanged(grid.refine(wet(64, 63), true, false), wet(64, 63));
        grid.wet(2, 2, 63);
        grid.wet(3, 1, 63);
        shallowSuppressed(grid.refine(wet(64, 63), true, false));
    }

    @Test
    void remoteLowerWaterDoesNotSupplyLocalSupport() {
        Grid grid = new Grid(40, 12, 12, 64);
        grid.wet(0, 0, 64);
        grid.rectangle(1, 0, 7, 0, 63);
        unchanged(grid.refine(wet(64, 63), true, false), wet(64, 63));
    }

    @Test
    void loweringPreservesAcceptedTerrainAndAnAlreadyDeeperBed() {
        assertEquals(
                new InlandWaterRefinement.Column(WaterBodyKind.RIVER, 64, 63, 55),
                cap().refine(wet(64, 55), true, false).column());
    }

    @Test
    void aTwoCellEnclosedLowPocketRisesToLargerHigherWaterAndKeepsItsBed() {
        Grid grid = pocket();
        grid.wet(0, 1, 63);
        var result = grid.refine(wet(63, 62), false, true);
        assertEquals(InlandWaterRefinement.Change.ENCLOSED_WATER_RAISED, result.change());
        assertEquals(
                new InlandWaterRefinement.Column(WaterBodyKind.RIVER, 63, 64, 62), result.column());
        assertEquals(55, grid.refine(wet(63, 55), false, true).column().solidTopY());
    }

    @Test
    void infillNeedsSixteenConnectedHigherCellsRatherThanARemovableSmallDonor() {
        Grid grid = new Grid(40, 12, 12, 64);
        grid.wet(0, 0, 63);
        for (int dx = 0; dx <= 3; dx++) {
            for (int dz = -(3 - dx); dz <= 3 - dx; dz++) {
                grid.wet(1 + dx, dz, 64);
            }
        }
        grid.dry(4, 0, 64, true);
        unchanged(grid.refine(wet(63, 62), false, true), wet(63, 62));
        grid.wet(4, 0, 64);
        assertEquals(64, grid.refine(wet(63, 62), false, true).column().surfaceY());
    }

    @Test
    void fiveCellLowComponentsAndLowBanksOrOtherOutletsArePreserved() {
        Grid broad = pocket();
        for (int[] p : new int[][] {{0, -1}, {0, 1}, {-1, 0}, {-1, -1}}) {
            broad.wet(p[0], p[1], 63);
        }
        unchanged(broad.refine(wet(63, 62), false, true), wet(63, 62));
        Grid bank = pocket();
        bank.dry(-1, 0, 63, false);
        unchanged(bank.refine(wet(63, 62), false, true), wet(63, 62));
        Grid outlet = pocket();
        outlet.wet(-1, 0, 62);
        unchanged(outlet.refine(wet(63, 62), false, true), wet(63, 62));
    }

    @Test
    void unknownHighBanksCanContainRaisedWaterButUnavailableBanksCannot() {
        Grid grid = pocket();
        grid.dry(-1, 0, 64, false);
        assertEquals(64, grid.refine(wet(63, 62), false, true).column().surfaceY());
        grid.available[grid.index(-1, 0)] = false;
        unchanged(grid.refine(wet(63, 62), false, true), wet(63, 62));
    }

    @Test
    void eachFlagControlsOnlyItsOwnDirection() {
        Grid cap = cap();
        unchanged(cap.refine(wet(64, 63), false, true), wet(64, 63));
        assertEquals(cap.refine(wet(64, 63), true, false), cap.refine(wet(64, 63), true, true));
        Grid pocket = pocket();
        unchanged(pocket.refine(wet(63, 62), true, false), wet(63, 62));
        assertEquals(
                pocket.refine(wet(63, 62), false, true), pocket.refine(wet(63, 62), true, true));
    }

    @Test
    void allMembersAgreeInBothQueryOrdersWithoutMutatingSources() {
        Grid grid = cap();
        grid.wet(0, -1, 64);
        grid.wet(1, -1, 64);
        int[] oldY = grid.y.clone();
        boolean[] oldWater = grid.water.clone();
        for (int[] p : new int[][] {{0, 0}, {0, -1}, {1, -1}, {1, -1}, {0, -1}, {0, 0}}) {
            shallowSuppressed(grid.at(p[0], p[1], wet(64, 63), true, false));
        }
        assertArrayEquals(oldY, grid.y);
        assertArrayEquals(oldWater, grid.water);
    }

    @Test
    void legacyAndRefinedScratchOffsetsYieldTheSameDecision() {
        Grid legacy = cap(new Grid(40, 12, 12, 64));
        Grid refined = cap(new Grid(44, 14, 14, 64));
        assertEquals(
                legacy.refine(wet(64, 63), true, true), refined.refine(wet(64, 63), true, true));
    }

    @Test
    void gridEdgesInvalidShapesAndBuildLimitTargetsArePreserved() {
        Grid edge = cap(new Grid(16, 0, 6, 64));
        unchanged(edge.refine(wet(64, 63), true, true), wet(64, 63));
        var malformed =
                InlandWaterPlateauRefinement.refine(
                        new boolean[4],
                        new boolean[4],
                        new boolean[3],
                        new int[4],
                        new boolean[4],
                        new boolean[4],
                        2,
                        1,
                        1,
                        wet(64, 63),
                        true,
                        true,
                        MIN_Y,
                        MAX_Y);
        unchanged(malformed, wet(64, 63));
        Grid low = new Grid(40, 12, 12, MIN_Y + 1);
        low.wet(0, 0, MIN_Y + 1);
        unchanged(low.refine(wet(MIN_Y + 1, MIN_Y), true, false), wet(MIN_Y + 1, MIN_Y));
        Grid high = new Grid(40, 12, 12, MAX_Y - 1);
        high.wet(0, 0, MAX_Y - 1);
        unchanged(high.refine(wet(MAX_Y - 1, MAX_Y - 2), false, true), wet(MAX_Y - 1, MAX_Y - 2));
    }

    private static Grid cap() {
        return cap(new Grid(40, 12, 12, 64));
    }

    private static Grid cap(Grid grid) {
        grid.rectangle(1, -6, 6, 6, 63);
        grid.wet(0, 0, 64);
        return grid;
    }

    private static Grid pocket() {
        Grid grid = new Grid(40, 12, 12, 64);
        grid.rectangle(1, -6, 6, 6, 64);
        grid.wet(0, 0, 63);
        return grid;
    }

    private static Grid smallSupportCap() {
        Grid grid = new Grid(40, 12, 12, 64);
        grid.wet(0, 0, 64);
        for (int[] p :
                new int[][] {{1, 0}, {1, -1}, {1, 1}, {2, 0}, {2, -1}, {2, 1}, {3, 0}, {1, 2}}) {
            grid.wet(p[0], p[1], 63);
        }
        return grid;
    }

    private static InlandWaterRefinement.Column wet(int head, int bed) {
        return new InlandWaterRefinement.Column(WaterBodyKind.RIVER, head, head, bed);
    }

    private static void shallowSuppressed(InlandWaterRefinement.Result result) {
        assertEquals(InlandWaterRefinement.Change.PERCHED_WATER_SUPPRESSED, result.change());
        assertEquals(
                new InlandWaterRefinement.Column(WaterBodyKind.NONE, 64, MIN_Y, 63),
                result.column());
    }

    private static void unchanged(
            InlandWaterRefinement.Result result, InlandWaterRefinement.Column original) {
        assertFalse(result.changed());
        assertEquals(original, result.column());
    }

    private static final class Grid {
        final int stride, cx, cz;
        final boolean[] inBounds, available, known, ocean, water;
        final int[] y;

        Grid(int stride, int cx, int cz, int bankY) {
            this.stride = stride;
            this.cx = cx;
            this.cz = cz;
            inBounds = new boolean[stride * stride];
            available = new boolean[inBounds.length];
            known = new boolean[inBounds.length];
            ocean = new boolean[inBounds.length];
            water = new boolean[inBounds.length];
            y = new int[inBounds.length];
            Arrays.fill(inBounds, true);
            Arrays.fill(available, true);
            Arrays.fill(known, true);
            Arrays.fill(y, bankY);
        }

        int index(int dx, int dz) {
            return (cx + dx) * stride + cz + dz;
        }

        void wet(int dx, int dz, int head) {
            int i = index(dx, dz);
            water[i] = true;
            known[i] = true;
            y[i] = head;
        }

        void dry(int dx, int dz, int height, boolean pixelKnown) {
            int i = index(dx, dz);
            water[i] = false;
            known[i] = pixelKnown;
            y[i] = height;
        }

        void rectangle(int minX, int minZ, int maxX, int maxZ, int head) {
            for (int x = minX; x <= maxX; x++) {
                for (int z = minZ; z <= maxZ; z++) {
                    wet(x, z, head);
                }
            }
        }

        InlandWaterRefinement.Result refine(InlandWaterRefinement.Column c, boolean s, boolean f) {
            return at(0, 0, c, s, f);
        }

        InlandWaterRefinement.Result at(
                int dx, int dz, InlandWaterRefinement.Column c, boolean s, boolean f) {
            return InlandWaterPlateauRefinement.refine(
                    inBounds, available, known, y, ocean, water, stride, cx + dx, cz + dz, c, s, f,
                    MIN_Y, MAX_Y);
        }
    }
}
