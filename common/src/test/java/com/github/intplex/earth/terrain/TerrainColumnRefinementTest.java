package com.github.intplex.earth.terrain;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertTrue;

import org.junit.jupiter.api.Test;

import java.util.Arrays;

class TerrainColumnRefinementTest {
    private static final int MIN_Y = -64;
    private static final int MAX_Y = 320;
    private static final int SEA_LEVEL = 63;

    @Test
    void modeOffPreservesTheExactColumnWithoutReadingSourceArrays() {
        var original = new TerrainColumnRefinement.Column(74, false);
        var result =
                TerrainColumnRefinement.refine(
                        null, null, null, null, null, 0, 0, 0, original, false, SEA_LEVEL, MIN_Y,
                        MAX_Y);
        assertSame(original, result.column());
        assertFalse(result.changed());

        var seaLevelHole = new TerrainColumnRefinement.Column(47, true);
        var disabledHole =
                TerrainColumnRefinement.refine(
                        null,
                        null,
                        null,
                        null,
                        null,
                        0,
                        0,
                        0,
                        seaLevelHole,
                        false,
                        SEA_LEVEL,
                        MIN_Y,
                        MAX_Y);
        assertSame(seaLevelHole, disabledHole.column());
        assertFalse(disabledHole.changed());
    }

    @Test
    void aStrictOneBlockPeakOverFlatOrOneBlockReliefIsLoweredToNeighborMaximum() {
        Grid flat = new Grid(5, 63);
        flat.y[flat.center()] = 64;
        var result = flat.refine();
        assertEquals(new TerrainColumnRefinement.Column(63, false), result.column());
        assertEquals(TerrainColumnRefinement.Change.SINGLE_BLOCK_PEAK_LOWERED, result.change());

        Grid lowRelief = new Grid(5, 63);
        lowRelief.y[lowRelief.center()] = 64;
        lowRelief.y[lowRelief.index(1, 1)] = 62;
        assertEquals(63, lowRelief.refine().column().terrainY());
    }

    @Test
    void positiveFilteringDoesNotInventOrRequireSurfaceWaterEvidence() {
        Grid grid = new Grid(5, 63);
        grid.y[grid.center()] = 64;
        Arrays.fill(grid.known, false);
        Arrays.fill(grid.water, false);
        assertEquals(63, grid.refine().column().terrainY());
    }

    @Test
    void aOneBlockPeakWithRawWaterKeepsItsFreshwaterShelf() {
        Grid wetShelf = new Grid(5, 86);
        wetShelf.y[wetShelf.center()] = 87;
        wetShelf.water[wetShelf.center()] = true;

        unchanged(wetShelf.refine(), 87, false);
    }

    @Test
    void aDryOneBlockPeakBesideAnyRawWaterNeighborKeepsItsShoreShelf() {
        for (int dx = -1; dx <= 1; dx++) {
            for (int dz = -1; dz <= 1; dz++) {
                boolean centerCell = dx == 0 && dz == 0;
                if (centerCell) {
                    continue;
                }
                Grid shoreShelf = new Grid(5, 86);
                shoreShelf.y[shoreShelf.center()] = 87;
                shoreShelf.water[shoreShelf.index(2 + dx, 2 + dz)] = true;

                unchanged(shoreShelf.refine(), 87, false);
            }
        }
    }

    @Test
    void rawWaterBeyondTheImmediateNeighborhoodDoesNotDisableDryPeakCorrection() {
        Grid dryPeak = new Grid(7, 86);
        dryPeak.y[dryPeak.center()] = 87;
        dryPeak.water[dryPeak.index(1, 1)] = true;

        var result = dryPeak.refine();
        assertEquals(new TerrainColumnRefinement.Column(86, false), result.column());
        assertEquals(TerrainColumnRefinement.Change.SINGLE_BLOCK_PEAK_LOWERED, result.change());
    }

    @Test
    void aLargerWetOutlierStillUsesTheExistingRobustTerrainCap() {
        Grid wetOutlier = new Grid(5, 86);
        wetOutlier.y[wetOutlier.center()] = 90;
        wetOutlier.water[wetOutlier.center()] = true;
        wetOutlier.water[wetOutlier.index(1, 1)] = true;

        var result = wetOutlier.refine();
        assertEquals(new TerrainColumnRefinement.Column(86, false), result.column());
        assertEquals(TerrainColumnRefinement.Change.POSITIVE_OUTLIER_LOWERED, result.change());
    }

    @Test
    void aOneBlockPeakNextToAnOceanSampleOrRoughReliefIsPreserved() {
        Grid coast = new Grid(5, 63);
        coast.y[coast.center()] = 64;
        coast.y[coast.index(1, 1)] = 62;
        coast.ocean[coast.index(1, 1)] = true;
        unchanged(coast.refine(), 64, false);

        Grid rough = new Grid(5, 63);
        rough.y[rough.center()] = 64;
        rough.y[rough.index(1, 1)] = 61;
        unchanged(rough.refine(), 64, false);
    }

    @Test
    void measuredWestPositiveOutlierIsCappedAtFullNeighborMaximum() {
        Grid grid = new Grid(5, 68);
        grid.y[grid.center()] = 74;
        grid.neighbors(68, 30, 67, 68, 67, 68, 70, 67);
        grid.ocean[grid.findNeighbor(30)] = true;
        assertEquals(
                74,
                TerrainMetricsKernel.suppressIsolatedPositiveSpike(74, 30, 70, 8, 0),
                "The existing full-relief guard leaves the measured peak unchanged");
        var result = grid.refine();
        assertEquals(new TerrainColumnRefinement.Column(70, false), result.column());
        assertEquals(TerrainColumnRefinement.Change.POSITIVE_OUTLIER_LOWERED, result.change());
        assertEquals(74, grid.y[grid.center()]);
    }

    @Test
    void aTallSingletonCanUseSixStablePeersDespiteTwoLowSourceOutliers() {
        Grid grid = new Grid(3, 84);
        grid.y[grid.center()] = 90;
        grid.neighbors(69, 82, 84, 84, 84, 85, 85, 86);
        grid.water[grid.center()] = true;

        var result = grid.refine();
        assertEquals(new TerrainColumnRefinement.Column(86, false), result.column());
        assertEquals(TerrainColumnRefinement.Change.POSITIVE_OUTLIER_LOWERED, result.change());
        assertEquals(90, grid.y[grid.center()]);
    }

    @Test
    void fiveStablePeersCannotCertifyTheAdditionalSingletonRule() {
        Grid grid = new Grid(3, 84);
        grid.y[grid.center()] = 90;
        grid.neighbors(60, 79, 82, 84, 84, 85, 85, 86);

        unchanged(grid.refine(), 90, false);
    }

    @Test
    void theAdditionalSingletonRuleDoesNotClipThreeBlockPeaksOrAnOceanBoundary() {
        Grid lowPeak = new Grid(3, 84);
        lowPeak.y[lowPeak.center()] = 89;
        lowPeak.neighbors(69, 82, 84, 84, 84, 85, 85, 86);
        unchanged(lowPeak.refine(), 89, false);

        Grid coast = new Grid(3, 84);
        coast.y[coast.center()] = 90;
        coast.neighbors(69, 82, 84, 84, 84, 85, 85, 86);
        coast.ocean[coast.findNeighbor(69)] = true;
        unchanged(coast.refine(), 90, false);
    }

    @Test
    void aSecondOceanNeighborPreventsLargePeakCorrectionAtAnOrdinaryCoast() {
        Grid grid = new Grid(5, 63);
        grid.y[grid.center()] = 67;
        grid.neighbors(61, 62, 62, 62, 63, 63, 63, 63);
        grid.ocean[grid.findNeighbor(61)] = true;
        grid.ocean[grid.findNeighbor(62)] = true;
        unchanged(grid.refine(), 67, false);
    }

    @Test
    void largerPeaksNeedATightMiddleSixInsteadOfAnyArbitraryLowNeighbor() {
        Grid grid = new Grid(5, 63);
        grid.y[grid.center()] = 80;
        grid.neighbors(63, 64, 65, 66, 67, 68, 69, 70);
        unchanged(grid.refine(), 80, false);
    }

    @Test
    void supportedRidgesPlateausAndTwoOrThreeBlockStepsArePreserved() {
        Grid ridge = new Grid(7, 71);
        ridge.y[ridge.index(3, 3)] = 73;
        ridge.y[ridge.index(3, 4)] = 73;
        unchanged(ridge.refineAt(3, 3), 73, false);
        unchanged(ridge.refineAt(3, 4), 73, false);
        for (int rise : new int[] {2, 3}) {
            Grid step = new Grid(5, 63);
            step.y[step.center()] = 63 + rise;
            unchanged(step.refine(), 63 + rise, false);
        }
    }

    @Test
    void legacyClippingCannotBeRestoredFromAnOlderUnfilteredPlane() {
        Grid older = new Grid(5, 68);
        older.y[older.center()] = 92;
        var clipped = new TerrainColumnRefinement.Column(70, false);
        var mismatch =
                TerrainColumnRefinement.refine(
                        older.inBounds,
                        older.y,
                        older.ocean,
                        older.known,
                        older.water,
                        5,
                        2,
                        2,
                        clipped,
                        true,
                        SEA_LEVEL,
                        MIN_Y,
                        MAX_Y);
        assertSame(clipped, mismatch.column());
        assertFalse(mismatch.changed());

        Grid legacy = new Grid(5, 68);
        legacy.y[legacy.center()] = 92;
        TerrainMetricsKernel.suppressIsolatedSpikes(legacy.inBounds, legacy.y, 5, 5);
        assertEquals(68, legacy.y[legacy.center()]);
        unchanged(legacy.refine(), 68, false);

        Grid accepted = new Grid(5, 68);
        accepted.y[accepted.center()] = 70;
        accepted.y[accepted.index(2, 3)] = 70;
        unchanged(accepted.refine(), 70, false);
    }

    @Test
    void measuredIsolatedNegativeOceanPixelIsRaisedOnlyToLowestNeighbor() {
        Grid grid = new Grid(5, 68);
        grid.y[grid.center()] = 30;
        grid.ocean[grid.center()] = true;
        grid.water[grid.center()] = true;
        grid.neighbors(68, 68, 68, 68, 67, 68, 74, 67);
        var result = grid.refine();
        assertEquals(new TerrainColumnRefinement.Column(67, false), result.column());
        assertEquals(TerrainColumnRefinement.Change.ISOLATED_OCEAN_HOLE_RAISED, result.change());
        assertEquals(30, grid.y[grid.center()]);
        assertTrue(grid.ocean[grid.center()], "The raw source ocean bit is not rewritten");
    }

    @Test
    void negativeRepairRequiresKnownWetCenterAndADeepLandEnclosure() {
        for (int missingEvidence = 0; missingEvidence < 5; missingEvidence++) {
            Grid grid = new Grid(5, 67);
            grid.y[grid.center()] = 30;
            grid.ocean[grid.center()] = true;
            grid.water[grid.center()] = true;
            switch (missingEvidence) {
                case 0 -> grid.known[grid.center()] = false;
                case 1 -> grid.water[grid.center()] = false;
                case 2 -> grid.ocean[grid.index(1, 1)] = true;
                case 3 -> grid.y[grid.index(1, 1)] = SEA_LEVEL - 1;
                default -> {
                    Arrays.fill(grid.y, 66);
                    grid.y[grid.center()] = 62; // Exactly four blocks: not a deep outlier.
                }
            }
            unchanged(grid.refine(), grid.y[grid.center()], true);
        }
    }

    @Test
    void measuredEastNegativePixelCanMeetASeaLevelBankWithoutInventingAHigherFloor() {
        Grid grid = seaLevelHole();
        Arrays.fill(grid.known, false);
        grid.known[grid.center()] = true;
        var result = grid.refine();
        assertEquals(new TerrainColumnRefinement.Column(63, false), result.column());
        assertEquals(TerrainColumnRefinement.Change.ISOLATED_OCEAN_HOLE_RAISED, result.change());
        assertEquals(47, grid.y[grid.center()]);
        assertTrue(grid.ocean[grid.center()]);

        Grid exactlyFourHighBanks = seaLevelHole();
        exactlyFourHighBanks.neighbors(63, 63, 63, 63, 64, 64, 64, 64);
        assertEquals(
                new TerrainColumnRefinement.Column(63, false),
                exactlyFourHighBanks.refine().column());
    }

    @Test
    void aSecondRawOceanPixelAnywhereInTheOuterRingPreservesTheSeaLevelHole() {
        for (int dx = -2; dx <= 2; dx++) {
            for (int dz = -2; dz <= 2; dz++) {
                if (Math.abs(dx) != 2 && Math.abs(dz) != 2) {
                    continue;
                }
                Grid grid = seaLevelHole();
                grid.ocean[grid.index(2 + dx, 2 + dz)] = true;
                grid.y[grid.index(2 + dx, 2 + dz)] = 30;
                unchanged(grid.refine(), 47, true);
            }
        }
    }

    @Test
    void theSeaLevelExtensionRequiresEveryOuterRingSampleAndACompleteFiveByFiveWindow() {
        for (int dx = -2; dx <= 2; dx++) {
            for (int dz = -2; dz <= 2; dz++) {
                if (Math.abs(dx) != 2 && Math.abs(dz) != 2) {
                    continue;
                }
                Grid grid = seaLevelHole();
                grid.inBounds[grid.index(2 + dx, 2 + dz)] = false;
                unchanged(grid.refine(), 47, true);
            }
        }
        Grid smallWindow = new Grid(3, 64);
        smallWindow.y[smallWindow.center()] = 47;
        smallWindow.ocean[smallWindow.center()] = true;
        smallWindow.water[smallWindow.center()] = true;
        smallWindow.neighbors(63, 64, 64, 64, 64, 64, 64, 64);
        unchanged(smallWindow.refine(), 47, true);
    }

    @Test
    void aFlatSeaLevelShoreOrFewerThanFourHigherBanksDoesNotCertifyEnclosure() {
        for (int highBanks = 0; highBanks < 4; highBanks++) {
            Grid grid = seaLevelHole();
            int[] heights = new int[8];
            Arrays.fill(heights, SEA_LEVEL);
            Arrays.fill(heights, 0, highBanks, SEA_LEVEL + 1);
            grid.neighbors(heights);
            unchanged(grid.refine(), 47, true);
        }
    }

    @Test
    void seaLevelEnclosureStillRequiresKnownWaterAtTheCenter() {
        Grid unknown = seaLevelHole();
        unknown.known[unknown.center()] = false;
        unchanged(unknown.refine(), 47, true);
        Grid dry = seaLevelHole();
        dry.water[dry.center()] = false;
        unchanged(dry.refine(), 47, true);
    }

    @Test
    void strictlyAboveSeaRepairKeepsItsExistingThreeByThreeEvidenceRequirement() {
        Grid smallWindow = new Grid(3, 68);
        smallWindow.y[smallWindow.center()] = 30;
        smallWindow.ocean[smallWindow.center()] = true;
        smallWindow.water[smallWindow.center()] = true;
        smallWindow.neighbors(68, 68, 68, 68, 67, 68, 74, 67);
        assertEquals(new TerrainColumnRefinement.Column(67, false), smallWindow.refine().column());

        Grid outerOcean = new Grid(5, 68);
        outerOcean.y[outerOcean.center()] = 30;
        outerOcean.ocean[outerOcean.center()] = true;
        outerOcean.water[outerOcean.center()] = true;
        outerOcean.neighbors(68, 68, 68, 68, 67, 68, 74, 67);
        outerOcean.ocean[outerOcean.index(0, 2)] = true;
        outerOcean.inBounds[outerOcean.index(4, 2)] = false;
        assertEquals(new TerrainColumnRefinement.Column(67, false), outerOcean.refine().column());
    }

    @Test
    void broadSeabedsAndRoughEnclosedBasinsAreNotRaised() {
        Grid seabed = new Grid(5, 30);
        Arrays.fill(seabed.ocean, true);
        Arrays.fill(seabed.water, true);
        unchanged(seabed.refine(), 30, true);

        Grid rough = new Grid(5, 67);
        rough.y[rough.center()] = 30;
        rough.ocean[rough.center()] = true;
        rough.water[rough.center()] = true;
        rough.neighbors(64, 65, 66, 67, 68, 69, 70, 71);
        unchanged(rough.refine(), 30, true);
    }

    @Test
    void unknownElevationEdgesAndBuildBoundsNeverBecomeEvidence() {
        for (int invalid = 0; invalid < 4; invalid++) {
            Grid grid = new Grid(5, 63);
            grid.y[grid.center()] = 64;
            switch (invalid) {
                case 0 -> grid.inBounds[grid.center()] = false;
                case 1 -> grid.inBounds[grid.index(1, 1)] = false;
                case 2 -> grid.y[grid.index(1, 1)] = MIN_Y - 1;
                default -> grid.y[grid.index(1, 1)] = MAX_Y;
            }
            unchanged(grid.refine(), 64, false);
        }
        Grid grid = new Grid(5, 63);
        grid.y[grid.index(0, 2)] = 64;
        unchanged(grid.refineAt(0, 2), 64, false);
        var current = new TerrainColumnRefinement.Column(63, false);
        unchanged(
                TerrainColumnRefinement.refine(
                        grid.inBounds,
                        grid.y,
                        grid.ocean,
                        grid.known,
                        grid.water,
                        6,
                        2,
                        2,
                        current,
                        true,
                        SEA_LEVEL,
                        MIN_Y,
                        MAX_Y),
                63,
                false);
        unchanged(
                TerrainColumnRefinement.refine(
                        grid.inBounds,
                        grid.y,
                        grid.ocean,
                        grid.known,
                        grid.water,
                        5,
                        2,
                        2,
                        current,
                        true,
                        MAX_Y,
                        MIN_Y,
                        MAX_Y),
                63,
                false);
    }

    @Test
    void simultaneousPositiveAndNegativeDecisionsDoNotCascadeAndPreserveAllInputs() {
        Grid grid = compoundWest(69);
        grid.y[grid.index(3, 4)] = 68;
        boolean[] bounds = grid.inBounds.clone(), ocean = grid.ocean.clone();
        boolean[] known = grid.known.clone(), water = grid.water.clone();
        int[] heights = grid.y.clone();
        var forward = decisions(grid, false);
        assertArrayEquals(forward, decisions(grid, true));
        // Repairing the north hole does not become new evidence for lowering
        // this otherwise +1 peak during the same immutable pass.
        assertEquals(new TerrainColumnRefinement.Column(69, false), forward[grid.index(3, 3)]);
        assertEquals(new TerrainColumnRefinement.Column(67, false), forward[grid.index(3, 2)]);
        assertArrayEquals(bounds, grid.inBounds);
        assertArrayEquals(ocean, grid.ocean);
        assertArrayEquals(known, grid.known);
        assertArrayEquals(water, grid.water);
        assertArrayEquals(heights, grid.y);
    }

    @Test
    void actualCompoundWestCaseIsIndependentOfWindowAndEvaluationOrder() {
        Grid grid = compoundWest(74);
        var first = decisions(grid, false);
        assertArrayEquals(first, decisions(grid, true));
        assertEquals(new TerrainColumnRefinement.Column(70, false), first[grid.index(3, 3)]);
        assertEquals(new TerrainColumnRefinement.Column(67, false), first[grid.index(3, 2)]);

        Grid left = grid.window(1, 1, 5), right = grid.window(2, 1, 5);
        assertEquals(left.refineAt(2, 2), right.refineAt(1, 2));
        assertEquals(left.refineAt(2, 1), right.refineAt(1, 1));
    }

    private static Grid seaLevelHole() {
        // Raw -930m at (-13844, -9078) maps to Y47 beside a Y63 bank.
        Grid grid = new Grid(5, 64);
        grid.y[grid.center()] = 47;
        grid.ocean[grid.center()] = true;
        grid.water[grid.center()] = true;
        grid.neighbors(63, 64, 64, 64, 64, 64, 64, 64);
        return grid;
    }

    private static Grid compoundWest(int positiveHead) {
        Grid grid = new Grid(7, 68);
        grid.y[grid.index(3, 3)] = positiveHead;
        grid.y[grid.index(3, 2)] = 30;
        grid.ocean[grid.index(3, 2)] = true;
        grid.water[grid.index(3, 2)] = true;
        grid.water[grid.index(3, 3)] = true;
        grid.y[grid.index(4, 2)] = 67;
        grid.y[grid.index(4, 3)] = 67;
        grid.y[grid.index(3, 4)] = 70;
        grid.y[grid.index(4, 4)] = 67;
        return grid;
    }

    private static TerrainColumnRefinement.Column[] decisions(Grid grid, boolean reverse) {
        var result = new TerrainColumnRefinement.Column[grid.y.length];
        int start = reverse ? grid.y.length - 1 : 0, end = reverse ? -1 : grid.y.length;
        for (int i = start; i != end; i += reverse ? -1 : 1) {
            result[i] = grid.refineAt(i / grid.stride, i % grid.stride).column();
        }
        return result;
    }

    private static void unchanged(
            TerrainColumnRefinement.Result result, int height, boolean ocean) {
        assertEquals(new TerrainColumnRefinement.Column(height, ocean), result.column());
        assertEquals(TerrainColumnRefinement.Change.NONE, result.change());
    }

    private static final class Grid {
        final int stride;
        final int[] y;
        final boolean[] inBounds, ocean, known, water;

        Grid(int size, int height) {
            stride = size;
            y = new int[size * size];
            inBounds = new boolean[size * size];
            ocean = new boolean[size * size];
            known = new boolean[size * size];
            water = new boolean[size * size];
            Arrays.fill(y, height);
            Arrays.fill(inBounds, true);
            Arrays.fill(known, true);
        }

        int index(int x, int z) {
            return x * stride + z;
        }

        int center() {
            return index(stride / 2, stride / 2);
        }

        TerrainColumnRefinement.Result refine() {
            return refineAt(stride / 2, stride / 2);
        }

        TerrainColumnRefinement.Result refineAt(int x, int z) {
            int index = index(x, z);
            return TerrainColumnRefinement.refine(
                    inBounds,
                    y,
                    ocean,
                    known,
                    water,
                    stride,
                    x,
                    z,
                    new TerrainColumnRefinement.Column(y[index], ocean[index]),
                    true,
                    SEA_LEVEL,
                    MIN_Y,
                    MAX_Y);
        }

        void neighbors(int... values) {
            assertEquals(8, values.length);
            int next = 0, center = stride / 2;
            for (int dx = -1; dx <= 1; dx++) {
                for (int dz = -1; dz <= 1; dz++) {
                    if (dx != 0 || dz != 0) {
                        y[index(center + dx, center + dz)] = values[next++];
                    }
                }
            }
        }

        int findNeighbor(int height) {
            int center = stride / 2;
            for (int dx = -1; dx <= 1; dx++) {
                for (int dz = -1; dz <= 1; dz++) {
                    boolean centerCell = dx == 0 && dz == 0;
                    if (centerCell) {
                        continue;
                    }
                    int neighbor = index(center + dx, center + dz);
                    if (y[neighbor] == height) {
                        return neighbor;
                    }
                }
            }
            throw new AssertionError("No matching neighbor");
        }

        Grid window(int startX, int startZ, int size) {
            Grid result = new Grid(size, 0);
            for (int x = 0; x < size; x++) {
                for (int z = 0; z < size; z++) {
                    int source = index(startX + x, startZ + z), target = result.index(x, z);
                    result.y[target] = y[source];
                    result.inBounds[target] = inBounds[source];
                    result.ocean[target] = ocean[source];
                    result.known[target] = known[source];
                    result.water[target] = water[source];
                }
            }
            return result;
        }
    }
}
