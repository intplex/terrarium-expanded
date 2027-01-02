package com.github.intplex.earth.terrain;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assertions.fail;

import com.github.intplex.earth.EarthGenConfig;

import org.junit.jupiter.api.Test;

import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.atomic.AtomicInteger;

class LandElevationRecoveryTest {
    private static final int X = -11665;
    private static final int Z = -26526;
    private static final LandElevationBoundary.PrimarySampler UNKNOWN_PRIMARY = (x, z) -> null;

    @Test
    void positivePrimaryLandUsesNoAdditionalInputs() {
        assertEquals(
                125.5,
                LandElevationRecovery.recoverMeters(
                        X,
                        Z,
                        8,
                        125.5,
                        (zoom, key, x, y) -> fail("Positive primary land is already resolved"),
                        (x, z) -> fail("Valid primary heights need no boundary inputs"),
                        (zoom, meters) -> fail("No recovery decision should be published")));
    }

    @Test
    void zeroAtTheNextZoomContinuesToTheFirstPositiveFinerSource() {
        List<Integer> sources = new ArrayList<>();
        List<Integer> observed = new ArrayList<>();
        double meters =
                LandElevationRecovery.recoverMeters(
                        X,
                        Z,
                        8,
                        0.0,
                        (zoom, key, x, y) -> {
                            sources.add(zoom);
                            assertTrue(zoom <= 10, "A successful source ends recovery");
                            return zoom == 9 ? 0.0 : 896.5078125;
                        },
                        UNKNOWN_PRIMARY,
                        (zoom, value) -> observed.add(zoom));
        assertEquals(896.5078125, meters);
        assertEquals(List.of(9, 10), sources.stream().distinct().toList());
        assertEquals(
                2,
                sources.size(),
                "Index-aligned finer recovery reads one weighted pixel per zoom");
        assertEquals(List.of(10), observed);
    }

    @Test
    void zeroAndNegativeFinerMeasurementsKeepAuthoritativeLandDryAtZero() {
        for (double primary : new double[] {0.0, -350.0}) {
            assertEquals(
                    0.0,
                    LandElevationRecovery.recoverMeters(
                            X,
                            Z,
                            8,
                            primary,
                            (zoom, key, x, y) -> zoom % 2 == 0 ? -20.0 : 0.0,
                            (x, z) ->
                                    fail(
                                            "No boundary calibration is needed without positive finer land"),
                            (zoom, meters) -> fail("No positive source was observed")));
        }
    }

    @Test
    void finestWorldGridDoesNotRequestUnsupportedLevels() {
        assertEquals(
                0.0,
                LandElevationRecovery.recoverMeters(
                        X * 16,
                        Z * 16,
                        12,
                        0.0,
                        (zoom, key, x, y) -> fail("No source finer than zoom twelve is supported"),
                        UNKNOWN_PRIMARY,
                        null));
    }

    @Test
    void requiredSourceFailureDoesNotBecomeInventedZeroGround() {
        assertThrows(
                TileUnavailableException.class,
                () ->
                        LandElevationRecovery.recoverMeters(
                                X, Z, 8, 0, (zoom, key, x, y) -> null, UNKNOWN_PRIMARY, null));
        assertThrows(
                TileUnavailableException.class,
                () ->
                        LandElevationRecovery.recoverMeters(
                                X,
                                Z,
                                8,
                                0,
                                (zoom, key, x, y) -> Double.NaN,
                                UNKNOWN_PRIMARY,
                                null));
    }

    @Test
    void finerSamplingRetainsTheExistingWorldGridAnchorAtNegativeAndEdgeCoordinates() {
        int half = EarthGenConfig.halfSpanForZoom(8);
        for (int[] point : new int[][] {{X, Z}, {-half, half - 1}, {half - 1, -half}, {-1, -1}}) {
            long expectedX = ((long) point[0] + half) * 2;
            long expectedZ = ((long) point[1] + half) * 2;
            double expected = 1.0 + expectedX / 1000.0 + expectedZ / 10000.0;
            double recovered =
                    LandElevationRecovery.recoverMeters(
                            point[0],
                            point[1],
                            8,
                            0,
                            (zoom, key, x, y) -> {
                                assertEquals(9, zoom);
                                long globalX = (long) key.x() * 256 + x;
                                long globalZ = (long) key.y() * 256 + y;
                                assertTrue(x >= 0 && x < 256 && y >= 0 && y < 256);
                                assertTrue(globalX < 256L << zoom);
                                assertTrue(globalZ < 256L << zoom);
                                return 1.0 + globalX / 1000.0 + globalZ / 10000.0;
                            },
                            UNKNOWN_PRIMARY,
                            null);
            assertEquals(expected, recovered, 1e-10);
        }
    }

    @Test
    void allowingFinerLandInterpolationDoesNotEnableFinerOceanRecovery() {
        assertTrue(
                OceanBathymetryRecovery.sampleBilinearMeters(
                                X,
                                Z,
                                8,
                                10,
                                (key, x, y) ->
                                        fail("Ocean-only interpolation cannot use finer grids"),
                                OceanBathymetryRecovery.InterpolationClamp.OCEAN_ONLY)
                        .isEmpty());
        AtomicInteger reads = new AtomicInteger();
        var depth =
                OceanBathymetryRecovery.sampleRecoveryChainMeters(
                        X,
                        Z,
                        8,
                        (zoom, key, x, y) -> {
                            assertEquals(
                                    8,
                                    zoom,
                                    "The ocean source chain must skip zoom ten in a zoom eight world");
                            reads.incrementAndGet();
                            return -200.0;
                        });
        assertEquals(-200.0, depth.orElseThrow());
        assertEquals(4, reads.get());
    }
}
