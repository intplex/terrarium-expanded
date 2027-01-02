package com.github.intplex.earth;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.github.intplex.earth.terrain.TerrainHeightMode;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;

import java.util.Random;

class EarthGenConfigGeometryRegressionTest {
    private static final double LEGACY_EQUATOR_CIRCUMFERENCE_METERS = 40_075_016.68557849;

    @AfterEach
    void restoreDefaults() {
        EarthGenConfig.setActiveZoom(EarthGenConfig.DEFAULT_ZOOM);
        EarthGenConfig.setActiveMaxTerrainY(EarthGenConfig.DEFAULT_MAX_MOUNTAIN_Y);
        EarthGenConfig.resetActiveTerrainProfile();
    }

    @Test
    void forwardCoordinatesRetainTheLegacyDoubleBitsAtEdgesAndAcrossTheWorld() {
        Random samples = new Random(0x4D45524341544F52L);
        for (int zoom = 8; zoom <= 12; zoom++) {
            int span = 256 << zoom;
            int half = span / 2;
            int[] globalPixels = {
                0,
                1,
                2,
                255,
                256,
                257,
                1023,
                1024,
                span / 4 - 1,
                span / 4,
                span / 4 + 1,
                half - 1,
                half,
                half + 1,
                3 * span / 4 - 1,
                3 * span / 4,
                3 * span / 4 + 1,
                span - 1024,
                span - 257,
                span - 256,
                span - 2,
                span - 1
            };
            for (int globalX : globalPixels) {
                for (int globalY : globalPixels) {
                    assertLegacyForwardBits(globalX - half, globalY - half, zoom);
                }
            }
            for (int index = 0; index < 256; index++) {
                assertLegacyForwardBits(
                        samples.nextInt(span) - half, samples.nextInt(span) - half, zoom);
            }
        }
    }

    @Test
    void equatorialBlockScalesRetainTheLegacyCircumferenceAndDoubleBits() {
        for (int zoom = 8; zoom <= 12; zoom++) {
            double expected = LEGACY_EQUATOR_CIRCUMFERENCE_METERS / (256 << zoom);
            assertEquals(
                    Double.doubleToLongBits(expected),
                    Double.doubleToLongBits(EarthGenConfig.metersPerBlockForZoom(zoom)));
        }
    }

    @Test
    void ordinaryGeographicPointsMatchAnIndependentInverseAwayFromCellEdges() {
        Random samples = new Random(0x494E56455253454CL);
        for (int zoom = 8; zoom <= 12; zoom++) {
            int checked = 0;
            while (checked < 256) {
                double latitude = -84.0 + samples.nextDouble() * 168.0;
                double longitude = -179.5 + samples.nextDouble() * 359.0;
                OraclePixel projected = independentInverse(latitude, longitude, zoom);
                // This oracle intentionally excludes edges: exact canonical
                // origins and their immediate neighbors have a separate contract.
                if (distanceFromInteger(projected.x()) < 1.0e-4
                        || distanceFromInteger(projected.y()) < 1.0e-4) {
                    continue;
                }
                int half = (256 << zoom) / 2;
                assertBlock(
                        (int) Math.floor(projected.x()) - half,
                        (int) Math.floor(projected.y()) - half,
                        latitude,
                        longitude,
                        zoom);
                checked++;
            }
        }
    }

    @Test
    void exactLegacyBlockOriginsRoundTripIndependentlyOfTheActiveProfile() {
        for (int zoom = 8; zoom <= 12; zoom++) {
            int half = (256 << zoom) / 2;
            EarthGenConfig.setActiveZoom(8 + (zoom - 8 + 2) % 5);
            EarthGenConfig.setActiveMaxTerrainY(1024);
            EarthGenConfig.setActiveTerrainProfile(
                    512,
                    8,
                    100,
                    TerrainHeightMode.SEA_LEVEL_DETAIL,
                    TerrainHeightMode.HIGH_ELEVATION_DETAIL);
            int[] positions = {
                -half, -half + 1, -14336 * (1 << (zoom - 8)), -1024, -1, 0, 1, 255, 256, half - 1
            };
            int activeZoom = EarthGenConfig.activeZoom();
            for (int x : positions) {
                for (int z : positions) {
                    FrozenGeo geographic = legacyForward(x, z, zoom);
                    assertLegacyForwardBits(x, z, zoom);
                    assertBlock(x, z, geographic.latitude(), geographic.longitude(), zoom);
                }
            }
            OraclePixel ordinary = independentInverse(43.6532, -79.3832, zoom);
            assertBlock(
                    (int) Math.floor(ordinary.x()) - half,
                    (int) Math.floor(ordinary.y()) - half,
                    43.6532,
                    -79.3832,
                    zoom);
            assertEquals(
                    activeZoom,
                    EarthGenConfig.activeZoom(),
                    "explicit-zoom geometry must not change the active profile");
            assertEquals(100, EarthGenConfig.activeSeaLevel());
            assertEquals(512, EarthGenConfig.activeMaxMountainY());
        }
    }

    @Test
    void immediateGeographicNeighborsKeepTheirSideOfCanonicalBlockEdges() {
        for (int zoom = 8; zoom <= 12; zoom++) {
            int half = (256 << zoom) / 2;
            int[] positions = {
                0, 1, -1, -half + 1, -half + 256, -half / 2, 255, half / 2, half - 1
            };
            for (int coordinate : positions) {
                double longitude = legacyForward(coordinate, 0, zoom).longitude();
                assertBlock(coordinate, 0, 0.0, longitude, zoom);
                assertBlock(coordinate - 1, 0, 0.0, Math.nextDown(longitude), zoom);
                assertBlock(coordinate, 0, 0.0, Math.nextUp(longitude), zoom);

                double latitude = legacyForward(0, coordinate, zoom).latitude();
                assertBlock(0, coordinate, latitude, 0.0, zoom);
                // Latitude increases northward while Minecraft Z increases southward.
                assertBlock(0, coordinate - 1, Math.nextUp(latitude), 0.0, zoom);
                assertBlock(0, coordinate, Math.nextDown(latitude), 0.0, zoom);
            }
        }
    }

    @Test
    void geographicEndpointsKeepTheOriginalWorldEdgeClamping() {
        for (int zoom = 8; zoom <= 12; zoom++) {
            int half = (256 << zoom) / 2;
            assertBlock(-half, 0, 0.0, -180.0, zoom);
            assertBlock(half - 1, 0, 0.0, 180.0, zoom);
            assertBlock(0, -half, 85.0511287798066, 0.0, zoom);
            assertBlock(0, half - 1, -85.0511287798066, 0.0, zoom);
            assertTrue(EarthGenConfig.blockToGeo(-half - 1, 0, zoom).isEmpty());
            assertTrue(EarthGenConfig.blockToGeo(half, 0, zoom).isEmpty());
            assertTrue(
                    EarthGenConfig.geoToBlock(Math.nextUp(85.0511287798066), 0.0, zoom).isEmpty());
            assertTrue(EarthGenConfig.geoToBlock(0.0, Math.nextUp(180.0), zoom).isEmpty());
        }
    }

    private static void assertLegacyForwardBits(int blockX, int blockZ, int zoom) {
        FrozenGeo expected = legacyForward(blockX, blockZ, zoom);
        var actual = EarthGenConfig.blockToGeo(blockX, blockZ, zoom).orElseThrow();
        String sample = "block=(" + blockX + "," + blockZ + ") zoom=" + zoom;
        assertEquals(
                Double.doubleToLongBits(expected.latitude()),
                Double.doubleToLongBits(actual.latitude()),
                "latitude " + sample);
        assertEquals(
                Double.doubleToLongBits(expected.longitude()),
                Double.doubleToLongBits(actual.longitude()),
                "longitude " + sample);
    }

    private static void assertBlock(
            int expectedX, int expectedZ, double latitude, double longitude, int zoom) {
        var actual = EarthGenConfig.geoToBlock(latitude, longitude, zoom).orElseThrow();
        String sample = "latitude=" + latitude + " longitude=" + longitude + " zoom=" + zoom;
        assertEquals(expectedX, actual.x(), "X at " + sample);
        assertEquals(expectedZ, actual.z(), "Z at " + sample);
    }

    // Frozen pre-extraction forward formula. Do not replace this oracle with
    // EarthGeometry or production projection helpers: its purpose is detecting
    // changes to existing geography, including seemingly harmless reordering.
    private static FrozenGeo legacyForward(int blockX, int blockZ, int zoom) {
        int span = 256 << zoom;
        int half = span / 2;
        double normalizedX = (blockX + half) / (double) span;
        double normalizedY = (blockZ + half) / (double) span;
        double longitude = normalizedX * 360.0 - 180.0;
        double mercatorN = Math.PI * (1.0 - (2.0 * normalizedY));
        double latitude = Math.toDegrees(Math.atan(Math.sinh(mercatorN)));
        return new FrozenGeo(latitude, longitude);
    }

    // Independent spherical Mercator inverse via atanh(sin(latitude)), instead
    // of the production log(tan(latitude) + sec(latitude)) expression.
    private static OraclePixel independentInverse(double latitude, double longitude, int zoom) {
        int span = 256 << zoom;
        double sine = Math.sin(Math.toRadians(latitude));
        double mercatorY = 0.5 * Math.log((1.0 + sine) / (1.0 - sine));
        double x = span / 2.0 + longitude * (span / 360.0);
        double y = span / 2.0 - mercatorY * (span / (2.0 * Math.PI));
        return new OraclePixel(x, y);
    }

    private static double distanceFromInteger(double value) {
        return Math.abs(value - Math.rint(value));
    }

    private record FrozenGeo(double latitude, double longitude) {}

    private record OraclePixel(double x, double y) {}
}
