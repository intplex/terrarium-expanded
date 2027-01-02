package com.github.intplex.earth.terrain;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assertions.fail;

import com.github.intplex.earth.EarthGenConfig;

import org.junit.jupiter.api.Test;

import java.util.LinkedHashMap;
import java.util.Map;
import java.util.concurrent.atomic.AtomicInteger;

class LandElevationBoundaryTest {
    private static final OceanBathymetryRecovery.SourceZoomMetersSampler FINE =
            (zoom, key, x, y) -> 1000.0;

    @Test
    void adjacentBiasMatchesPrimaryAndFadesMonotonicallyIntoUnchangedInterior() {
        LandElevationBoundary.PrimarySampler primary = (x, z) -> x < 0 ? 800.0 : 0.0;
        double previous = 800.0;
        assertEquals(800.0, conditioned(0, 0, primary));
        for (int x = 1; x <= LandElevationBoundary.RADIUS; x++) {
            double value = conditioned(x, 0, primary);
            assertTrue(value >= previous && value <= 1000.0);
            previous = value;
        }
        assertEquals(1000.0, conditioned(7, 0, primary));
        assertEquals(1000.0, conditioned(14, 12, primary));
    }

    @Test
    void cornerBiasesCombineWithoutOvershootAndDoNotDependOnQueryOrder() {
        LandElevationBoundary.PrimarySampler primary =
                (x, z) -> x < 0 ? 800.0 : z < 0 ? 850.0 : 0.0;
        assertEquals(825.0, conditioned(0, 0, primary));
        Map<Integer, Long> forward = new LinkedHashMap<>();
        for (int x = 0; x < 16; x++) {
            forward.put(x, Double.doubleToLongBits(conditioned(x, x / 2, primary)));
        }
        for (int x = 15; x >= 0; x--) {
            double value = conditioned(x, x / 2, primary);
            assertTrue(value >= 800 && value <= 1000);
            assertEquals(forward.get(x).longValue(), Double.doubleToLongBits(value));
        }
    }

    @Test
    void zeroInfluenceRadiusNeverReadsRawOrFinerInputs() {
        AtomicInteger primaryReads = new AtomicInteger();
        double value =
                LandElevationBoundary.conditionMeters(
                        0,
                        0,
                        8,
                        10,
                        1000,
                        (zoom, key, x, y) -> fail("There is no contributing fine anchor"),
                        (x, z) -> {
                            assertTrue(
                                    Math.abs(x) + Math.abs(z) < LandElevationBoundary.RADIUS,
                                    "A radius-eight source can fail and must never be requested when its weight is zero");
                            primaryReads.incrementAndGet();
                            return 0.0;
                        });
        assertEquals(1000, value);
        assertEquals(4 * (LandElevationBoundary.RADIUS - 1), primaryReads.get());
    }

    @Test
    void distantConflictingAnchorFadesOutWithoutMovingTheAdjacentEdge() {
        LandElevationBoundary.PrimarySampler atSeven =
                (x, z) -> x == -1 && z == 0 ? 800.0 : x == 7 && z == 0 ? 1100.0 : 0.0;
        LandElevationBoundary.PrimarySampler atEight =
                (x, z) -> x == -1 && z == 0 ? 800.0 : x == 8 && z == 0 ? 1100.0 : 0.0;
        assertEquals(800.0, conditioned(0, 0, atSeven), 1.0);
        assertEquals(800.0, conditioned(0, 0, atEight));
        assertTrue(Math.abs(conditioned(0, 0, atSeven) - conditioned(0, 0, atEight)) < 1);
    }

    @Test
    void waterOrUnknownPrimaryStopsTheSearchBeforeFartherLand() {
        AtomicInteger finerReads = new AtomicInteger();
        double value =
                LandElevationBoundary.conditionMeters(
                        0,
                        0,
                        8,
                        10,
                        1000,
                        (zoom, key, x, y) -> {
                            finerReads.incrementAndGet();
                            return 1000.0;
                        },
                        (x, z) -> {
                            if (z == 0 && x == -1) {
                                return null;
                            }
                            assertFalse(
                                    z == 0 && x < -1,
                                    "A coastline or unknown cell cannot be crossed to seek an anchor");
                            return 0.0;
                        });
        assertEquals(1000, value);
        assertEquals(0, finerReads.get());
    }

    @Test
    void nonpositiveFinerPeerIsNotAnElevationAnchor() {
        double value =
                LandElevationBoundary.conditionMeters(
                        0,
                        0,
                        8,
                        10,
                        1000,
                        (zoom, key, x, y) -> 0.0,
                        (x, z) -> {
                            assertFalse(z == 0 && x < -1);
                            return z == 0 && x == -1 ? 800.0 : 0.0;
                        });
        assertEquals(1000, value);
    }

    @Test
    void conditioningCannotPushAuthoritativeLandBelowZero() {
        assertEquals(
                0,
                LandElevationBoundary.conditionMeters(
                        0, 0, 8, 10, 10, FINE, (x, z) -> z == 0 && x == -1 ? 1.0 : 0.0));
    }

    @Test
    void failedRequiredAnchorSourceDoesNotBecomeFabricatedTerrain() {
        assertThrows(
                TileUnavailableException.class,
                () ->
                        LandElevationBoundary.conditionMeters(
                                0,
                                0,
                                8,
                                10,
                                1000,
                                (zoom, key, x, y) -> null,
                                (x, z) -> x == -1 && z == 0 ? 800.0 : 0.0));
    }

    @Test
    void earthEdgesStopBeforeAnyOutOfBoundsSourceRead() {
        int half = EarthGenConfig.halfSpanForZoom(8);
        assertEquals(
                1000,
                LandElevationBoundary.conditionMeters(
                        -half,
                        -half,
                        8,
                        10,
                        1000,
                        FINE,
                        (x, z) -> {
                            assertTrue(x >= -half && x < half && z >= -half && z < half);
                            return 0.0;
                        }));
    }

    private static double conditioned(int x, int z, LandElevationBoundary.PrimarySampler primary) {
        return LandElevationBoundary.conditionMeters(x, z, 8, 10, 1000, FINE, primary);
    }
}
