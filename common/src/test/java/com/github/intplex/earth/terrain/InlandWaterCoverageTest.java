package com.github.intplex.earth.terrain;

import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import org.junit.jupiter.api.Test;

import java.util.function.IntBinaryOperator;

class InlandWaterCoverageTest {
    private static final IntBinaryOperator NO_READ =
            (x, z) -> {
                throw new AssertionError("Unexpected neighbor read");
            };

    @Test
    void onlyAmbiguousCoarseWaterNeedsNeighbors() {
        for (int zoom = 8; zoom <= 10; zoom++) {
            assertFalse(InlandWaterCoverage.accepts(zoom, 0, NO_READ));
            assertFalse(InlandWaterCoverage.accepts(zoom, 48, NO_READ));
            assertTrue(InlandWaterCoverage.accepts(zoom, 128, NO_READ));
            assertTrue(InlandWaterCoverage.accepts(zoom, 240, NO_READ));
        }
        for (int zoom = 11; zoom <= 12; zoom++) {
            assertTrue(
                    InlandWaterCoverage.accepts(zoom, 0, NO_READ), "Faint but seasonally eligible");
            assertTrue(InlandWaterCoverage.accepts(zoom, 64, NO_READ));
        }
    }

    @Test
    void thinChannelsNeedTwoSidedSupportAndWeakerBanks() {
        assertTrue(InlandWaterCoverage.accepts(8, 64, (x, z) -> x == 0 ? 64 : 0));
        assertTrue(InlandWaterCoverage.accepts(8, 64, (x, z) -> z == 0 ? 64 : 0));
        assertTrue(InlandWaterCoverage.accepts(8, 64, (x, z) -> x == z ? 64 : 0));
        assertTrue(InlandWaterCoverage.accepts(8, 64, (x, z) -> x == -z ? 64 : 0));
        assertTrue(InlandWaterCoverage.accepts(8, 64, (x, z) -> z != 0 ? 0 : x < 0 ? 32 : 128));
        assertFalse(InlandWaterCoverage.accepts(8, 64, (x, z) -> z != 0 ? 0 : x < 0 ? 16 : 128));
        assertFalse(InlandWaterCoverage.accepts(8, 96, (x, z) -> x < 0 ? 240 : x == 0 ? 96 : 0));
        assertFalse(InlandWaterCoverage.accepts(8, 80, (x, z) -> 80));
    }

    @Test
    void tiedBankNeedsStrongerEvidenceAlongTheChannel() {
        assertTrue(InlandWaterCoverage.accepts(8, 64, (x, z) -> x >= 0 ? 64 : 0));
        assertTrue(InlandWaterCoverage.accepts(8, 64, (x, z) -> z <= 0 ? 64 : 0));
        assertFalse(InlandWaterCoverage.accepts(8, 64, (x, z) -> x < 0 ? 0 : z == 0 ? 64 : 32));
        assertFalse(InlandWaterCoverage.accepts(8, 64, (x, z) -> x < 0 ? 0 : x == 0 ? 64 : 128));
    }

    @Test
    void keepLocalPeaksWithoutTreatingAnAbsentTileAsAnEmptyBank() {
        assertTrue(InlandWaterCoverage.accepts(8, 64, (x, z) -> 0));
        assertTrue(InlandWaterCoverage.accepts(8, 96, (x, z) -> x >= 0 ? 96 : 0));
        assertTrue(InlandWaterCoverage.accepts(8, 96, (x, z) -> 96));
        assertFalse(
                InlandWaterCoverage.accepts(
                        8, 96, (x, z) -> x == -1 && z == -1 ? InlandWaterCoverage.UNAVAILABLE : 0));
    }
}
