package com.github.intplex.earth.terrain;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assertions.fail;

import com.github.intplex.earth.EarthGenConfig;

import org.junit.jupiter.api.Test;

import java.util.LinkedHashMap;
import java.util.Map;
import java.util.function.BiFunction;

class LandElevationGapTest {
    private static final LandElevationBoundary.PrimarySampler NEGATIVE_LAND = (x, z) -> -30.0;

    @Test
    void fourColumnNegativeStripUsesObservedOpposingFinerLandAndRecordsTheInterpolation() {
        var source = source((x, z) -> z < -3 || z > 0 ? 3000.0 + 2.0 * z : -30.0);
        var observer =
                new LandElevationRecovery.RecoveryObserver() {
                    boolean gap;

                    @Override
                    public void recovered(int zoom, double meters) {
                        fail("This is an interpolation, not a direct positive pixel");
                    }

                    @Override
                    public void gapRecovered(int zoom, double meters) {
                        assertEquals(10, zoom);
                        assertEquals(3000.0, meters);
                        gap = true;
                    }
                };
        assertEquals(
                3000.0,
                LandElevationRecovery.recoverMeters(
                        0, 0, 8, -30.0, source, NEGATIVE_LAND, observer));
        assertTrue(observer.gap);
    }

    @Test
    void interpolationIsIndependentOfQueryOrderAndDoesNotRecursivelyFillBroadGaps() {
        var source = source((x, z) -> z < -3 || z > 0 ? 3000.0 + 2.0 * z : -30.0);
        Map<Integer, Double> forward = new LinkedHashMap<>();
        for (int z = -3; z <= 0; z++) {
            forward.put(z, recovered(0, z, source, NEGATIVE_LAND));
        }
        for (int z = 0; z >= -3; z--) {
            assertEquals(3000.0 + 2.0 * z, recovered(0, z, source, NEGATIVE_LAND));
        }
        for (int z = 0; z >= -3; z--) {
            assertEquals(forward.get(z), recovered(0, z, source, NEGATIVE_LAND));
        }
        assertEquals(
                0.0,
                recovered(
                        0, 0, source((x, z) -> Math.abs(z) >= 8 ? 3000.0 : -30.0), NEGATIVE_LAND));
    }

    @Test
    void shorterObservedBracketWinsOverMoreDistantCrossAxisAnchors() {
        var source =
                source((x, z) ->
                        z == 0 && Math.abs(x) == 3
                                ? 150.0
                                : x == 0 && z == -2 ? 1000.0 : x == 0 && z == 2 ? 1100.0 : -30.0);
        assertEquals(1050.0, recovered(0, 0, source, NEGATIVE_LAND));
    }

    @Test
    void aNegativeLandBasinWithinOneSourceTileIsNotFilledDespitePositiveRims() {
        var source = source((x, z) -> z < 7 || z > 10 ? 3000.0 + 2.0 * z : -30.0);
        assertEquals(
                0.0,
                recovered(10, 10, source, NEGATIVE_LAND),
                "Bracketing high land alone does not establish a source seam defect");
    }

    @Test
    void coarsePrimaryRimsAndMixedResolutionAnchorsDoNotEstablishAFinerSourceGap() {
        assertEquals(
                0.0,
                recovered(
                        0,
                        0,
                        source((x, z) -> -30.0),
                        (x, z) -> Math.abs(x) == 1 && z == 0 ? 25.0 : -30.0));
        assertEquals(
                0.0,
                recovered(
                        0,
                        0,
                        source((x, z) -> x >= 1 ? 3000.0 : -30.0),
                        (x, z) -> x == -1 && z == 0 ? 25.0 : -30.0));
    }

    @Test
    void differentFirstPositiveLevelsAreResampledAtOneCommonFinerLevel() {
        OceanBathymetryRecovery.SourceZoomMetersSampler source =
                (zoom, key, x, y) -> {
                    int z = worldZ(zoom, key, y);
                    if (z >= -3 && z <= 0 || z == 1 && zoom < 12) {
                        return -30.0;
                    }
                    return zoom >= 10 ? 3000.0 + 2.0 * z : -30.0;
                };
        assertEquals(
                3000.0,
                recovered(0, 0, source, NEGATIVE_LAND),
                "North first resolves at zoom ten, south at twelve, but both are positive at twelve");
    }

    @Test
    void aPrimaryAnchorRequiresActualCommonFinerSupportAndRetainsPrimaryBoundaryConditioning() {
        OceanBathymetryRecovery.SourceZoomMetersSampler source =
                (zoom, key, x, y) -> {
                    int wx = worldX(zoom, key, x), wz = worldZ(zoom, key, y);
                    if (wz != 0) {
                        return -30.0;
                    }
                    if (wx == -1) {
                        return zoom >= 10 ? 800.0 : -30.0;
                    }
                    return wx == 1 ? 1000.0 : -30.0;
                };
        assertEquals(
                700.0,
                recovered(0, 0, source, (x, z) -> x == -1 && z == 0 ? 600.0 : -30.0),
                "Common zoom ten interpolates 900m, then preserves the observed 200m primary/finer boundary bias");
    }

    @Test
    void aOneSidedCoastOrUnknownMaskCannotBeCrossedToReachFartherHighGround() {
        var source = source((x, z) -> x <= -2 || x >= 1 ? 3000.0 : -30.0);
        assertEquals(
                0.0,
                recovered(
                        0,
                        0,
                        source,
                        (x, z) -> {
                            assertTrue(
                                    x >= -1,
                                    "Never sample beyond the intervening water/unknown column");
                            return x == -1 ? null : -30.0;
                        }));
        assertEquals(
                0.0, recovered(0, 0, source((x, z) -> z >= 1 ? 3000.0 : -30.0), NEGATIVE_LAND));
    }

    @Test
    void genuineZeroObservationsAndZeroShorelinesStayUnchanged() {
        assertEquals(
                0.0,
                LandElevationRecovery.recoverMeters(
                        0,
                        0,
                        8,
                        0.0,
                        source((x, z) -> -30.0),
                        (x, z) -> fail("Zero primary land is not a negative gap"),
                        null));
        assertEquals(
                0.0,
                LandElevationRecovery.recoverMeters(
                        0,
                        0,
                        8,
                        -30.0,
                        (zoom, key, x, y) -> 0.0,
                        (x, z) -> fail("A zero finer observation is not a negative gap"),
                        null));
        assertEquals(
                0.0,
                recovered(
                        0,
                        0,
                        source((x, z) -> x <= -2 || x >= 2 ? 3000.0 : -30.0),
                        (x, z) -> x == -1 || x == 1 ? 0.0 : -30.0));
    }

    @Test
    void missingRequiredAnchorDataStillFailsRatherThanInventingLand() {
        assertThrows(
                TileUnavailableException.class,
                () ->
                        recovered(
                                0,
                                0,
                                (zoom, key, x, y) -> worldX(zoom, key, x) == -1 ? null : -30.0,
                                NEGATIVE_LAND));
    }

    @Test
    void searchCannotCrossEarthEdges() {
        int half = EarthGenConfig.halfSpanForZoom(8);
        assertEquals(
                0.0,
                recovered(
                        -half,
                        -half,
                        source((x, z) -> -30.0),
                        (x, z) -> {
                            assertTrue(x >= -half && x < half && z >= -half && z < half);
                            return -30.0;
                        }));
    }

    private static double recovered(
            int x,
            int z,
            OceanBathymetryRecovery.SourceZoomMetersSampler source,
            LandElevationBoundary.PrimarySampler primary) {
        return LandElevationRecovery.recoverMeters(x, z, 8, -30.0, source, primary, null);
    }

    private static OceanBathymetryRecovery.SourceZoomMetersSampler source(
            BiFunction<Integer, Integer, Double> meters) {
        return (zoom, key, x, y) ->
                zoom == 10 ? meters.apply(worldX(zoom, key, x), worldZ(zoom, key, y)) : -30.0;
    }

    private static int worldX(int zoom, TileKey key, int x) {
        return ((key.x() * 256 + x) >> (zoom - 8)) - 32768;
    }

    private static int worldZ(int zoom, TileKey key, int z) {
        return ((key.y() * 256 + z) >> (zoom - 8)) - 32768;
    }
}
