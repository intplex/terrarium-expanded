package com.github.intplex.earth.terrain;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

import org.junit.jupiter.api.Test;

/** These pure decisions need neither Minecraft bootstrap nor a world. */
class MappedWaterPolicyTest {
    @Test
    void inlandPlacementRequiresBothTheFeatureAndStableEarthNoiseSettings() {
        assertTrue(MappedWaterPolicy.inlandWaterPlacementEnabled(true, true));
        assertFalse(MappedWaterPolicy.inlandWaterPlacementEnabled(false, true));
        assertFalse(MappedWaterPolicy.inlandWaterPlacementEnabled(true, false));
        assertFalse(MappedWaterPolicy.inlandWaterPlacementEnabled(false, false));
    }

    @Test
    void oceanClassificationAtTheSeaFloorDoesNotImplyAWetBand() {
        assertEquals(62, MappedWaterPolicy.mappedWaterSurface(61, 63, true, null));
        assertNull(MappedWaterPolicy.mappedWaterSurface(62, 63, true, null));
        assertNull(MappedWaterPolicy.mappedWaterSurface(63, 63, true, null));
        assertFalse(MappedWaterPolicy.hasOceanWaterBand(62, 63, true));
        assertFalse(MappedWaterPolicy.hasOceanWaterBand(61, 63, false));
        assertEquals(
                MappedWaterPolicy.NO_SURFACE_WATER,
                MappedWaterPolicy.mappedWaterSurfaceY(62, 63, true, false, 100));
    }

    @Test
    void loweredInlandBedsRetainOnlyTheirMappedInlandCandidate() {
        assertNull(MappedWaterPolicy.mappedWaterSurface(58, 63, false, null));
        assertEquals(61, MappedWaterPolicy.mappedWaterSurface(58, 63, false, 61));
        assertEquals(61, MappedWaterPolicy.mappedWaterSurfaceY(58, 63, false, true, 61));
        assertNull(MappedWaterPolicy.oceanRepairSeedSurface(58, 63, false, -64, 320));
        assertTrue(MappedWaterPolicy.hasInlandWaterBand(58, 61, -64, 320));
        assertEquals(59, MappedWaterPolicy.inlandBandMin(58, 61, -64, 320));
    }

    @Test
    void candidatesRemainSeparateFromTheExistenceOfAnInRangeWaterBand() {
        assertEquals(62, MappedWaterPolicy.mappedWaterSurface(70, 63, false, 62));
        assertFalse(MappedWaterPolicy.hasInlandWaterBand(70, 62, -64, 320));
        assertNull(MappedWaterPolicy.inlandBandMin(70, 62, -64, 320));
        assertEquals(62, MappedWaterPolicy.permittedWaterCeiling(70, 62, -64, 320));
        assertEquals(70, MappedWaterPolicy.permittedWaterCeiling(70, null, -64, 320));
    }

    @Test
    void dimensionBoundsAreHalfOpenAndRequireBothBedAndInlandHead() {
        assertTrue(MappedWaterPolicy.hasInlandWaterBand(-64, -63, -64, 320));
        assertEquals(-63, MappedWaterPolicy.inlandBandMin(-64, -63, -64, 320));
        assertFalse(MappedWaterPolicy.hasInlandWaterBand(-65, 62, -64, 320));
        assertFalse(MappedWaterPolicy.hasInlandWaterBand(319, 320, -64, 320));
        assertFalse(MappedWaterPolicy.hasInlandWaterBand(320, 321, -64, 320));
        assertFalse(MappedWaterPolicy.hasInlandWaterBand(62, 62, -64, 320));
        assertFalse(MappedWaterPolicy.hasInlandWaterBand(20, -65, -64, 320));
        assertFalse(MappedWaterPolicy.hasInlandWaterBand(0, 10, 0, 0));
        assertNull(MappedWaterPolicy.inlandBandMin(58, null, -64, 320));
        assertEquals(-64, MappedWaterPolicy.permittedWaterCeiling(-100, -64, -64, 320));
        assertEquals(20, MappedWaterPolicy.permittedWaterCeiling(20, -65, -64, 320));
        assertEquals(20, MappedWaterPolicy.permittedWaterCeiling(20, 320, -64, 320));
    }

    @Test
    void oceanRepairNeedsAnInRangeOceanCandidateWithoutUsingInlandWater() {
        assertEquals(62, MappedWaterPolicy.oceanRepairSeedSurface(58, 63, true, -64, 320));
        assertNull(MappedWaterPolicy.oceanRepairSeedSurface(62, 63, true, -64, 320));
        assertNull(MappedWaterPolicy.oceanRepairSeedSurface(58, 63, true, 63, 320));
        assertNull(MappedWaterPolicy.oceanRepairSeedSurface(58, 63, true, -64, 62));
    }

    @Test
    void bothApiFormsMatchThePreviousDiagnosticArithmeticAcrossSeaLevels() {
        for (int seaLevel : new int[] {-128, 0, 63, 256}) {
            for (int solidTopY = seaLevel - 3; solidTopY <= seaLevel + 3; solidTopY++) {
                for (boolean ocean : new boolean[] {false, true}) {
                    for (Integer inland :
                            new Integer[] {null, seaLevel - 20, seaLevel - 1, seaLevel + 20}) {
                        Integer expected =
                                previousDiagnosticSurface(solidTopY, seaLevel, ocean, inland);
                        assertEquals(
                                expected,
                                MappedWaterPolicy.mappedWaterSurface(
                                        solidTopY, seaLevel, ocean, inland));
                        assertEquals(
                                expected == null
                                        ? MappedWaterPolicy.NO_SURFACE_WATER
                                        : expected.intValue(),
                                MappedWaterPolicy.mappedWaterSurfaceY(
                                        solidTopY,
                                        seaLevel,
                                        ocean,
                                        inland != null,
                                        inland == null ? 0 : inland));
                    }
                }
            }
        }
    }

    @Test
    void nullableDiagnosticFormPreservesAnExplicitValueEvenWhenItMatchesThePrimitiveSentinel() {
        assertEquals(
                Integer.MIN_VALUE,
                MappedWaterPolicy.mappedWaterSurface(0, 63, false, Integer.MIN_VALUE));
    }

    private static Integer previousDiagnosticSurface(
            int solidTopY, int seaLevel, boolean ocean, Integer inlandWaterY) {
        Integer surface = ocean && solidTopY < seaLevel - 1 ? seaLevel - 1 : null;
        if (inlandWaterY == null) {
            return surface;
        }
        if (surface == null) {
            return inlandWaterY;
        }
        return Math.max(surface, inlandWaterY);
    }
}
