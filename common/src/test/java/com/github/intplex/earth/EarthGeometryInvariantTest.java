package com.github.intplex.earth;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.github.intplex.earth.EarthProjection.GeoBounds;

import org.junit.jupiter.api.Test;

import java.util.Random;

class EarthGeometryInvariantTest {
    private static final double RADIUS = 6_378_137.0;

    @Test
    void sphericalAreaIsAdditiveAcrossIndependentLatitudeAndLongitudePartitions() {
        Random random = new Random(0x4152454150415254L);
        for (int sample = 0; sample < 96; sample++) {
            double west = -175.0 + random.nextDouble() * 280.0;
            double east = west + 0.01 + random.nextDouble() * 60.0;
            double south = -89.0 + random.nextDouble() * 150.0;
            double north = south + 0.01 + random.nextDouble() * (89.0 - south - 0.01);
            double cutLongitude = west + (east - west) * (0.2 + random.nextDouble() * 0.6);
            double cutLatitude = south + (north - south) * (0.2 + random.nextDouble() * 0.6);

            double whole = area(west, south, east, north);
            double partitioned =
                    area(west, south, cutLongitude, cutLatitude)
                            + area(cutLongitude, south, east, cutLatitude)
                            + area(west, cutLatitude, cutLongitude, north)
                            + area(cutLongitude, cutLatitude, east, north);

            // Area is an integral: disjoint partitions must add up, regardless of
            // how the implementation computes each rectangle. Midpoint width *
            // meridional height would violate this latitude-partition property.
            assertEquals(whole, partitioned, whole * 1.0e-13 + 0.001, "partition " + sample);
        }
    }

    @Test
    void longitudeRotationsAndEquatorialReflectionPreserveAreaAndDimensions() {
        Random random = new Random(0x535048455245L);
        for (int sample = 0; sample < 96; sample++) {
            double west = -100.0 + random.nextDouble() * 100.0;
            double east = west + 0.1 + random.nextDouble() * 80.0;
            double south = -80.0 + random.nextDouble() * 120.0;
            double north = south + 0.1 + random.nextDouble() * (85.0 - south - 0.1);
            double rotation = -50.0 + random.nextDouble() * 100.0;
            var original =
                    EarthGeometry.measure(new GeoBounds(west, south, east, north)).orElseThrow();
            var rotated =
                    EarthGeometry.measure(
                                    new GeoBounds(west + rotation, south, east + rotation, north))
                            .orElseThrow();
            var reflected =
                    EarthGeometry.measure(new GeoBounds(west, -north, east, -south)).orElseThrow();

            // These are sphere isometries, independent of any area formula.
            double areaTolerance = original.areaSquareMeters() * 1.0e-13;
            assertEquals(original.areaSquareMeters(), rotated.areaSquareMeters(), areaTolerance);
            assertEquals(original.areaSquareMeters(), reflected.areaSquareMeters(), areaTolerance);
            assertEquals(original.northSouthMeters(), reflected.northSouthMeters(), 1.0e-8);
            assertEquals(
                    original.eastWestMetersAtCenterLatitude(),
                    reflected.eastWestMetersAtCenterLatitude(),
                    1.0e-8);
        }

        double[] longitudes = {-180.0, -127.0, -31.0, 9.0, 80.0, 180.0};
        double[] latitudes = {-90.0, -60.0, -15.0, 7.0, 61.0, 90.0};
        double tiledSphere = 0.0;
        for (int x = 1; x < longitudes.length; x++) {
            for (int y = 1; y < latitudes.length; y++) {
                tiledSphere +=
                        area(longitudes[x - 1], latitudes[y - 1], longitudes[x], latitudes[y]);
            }
        }
        assertEquals(4.0 * Math.PI * RADIUS * RADIUS, tiledSphere, 1.0);
    }

    @Test
    void ordinaryDistancesAgreeWithAnIndependentThreeDimensionalArcOracle() {
        Random random = new Random(0x44495354414e4345L);
        for (int sample = 0; sample < 160; sample++) {
            double latitudeA = -89.0 + random.nextDouble() * 178.0;
            double longitudeA = -180.0 + random.nextDouble() * 360.0;
            double latitudeB = -89.0 + random.nextDouble() * 178.0;
            double longitudeB = -180.0 + random.nextDouble() * 360.0;
            double expected = vectorArcMeters(latitudeA, longitudeA, latitudeB, longitudeB);
            double actual =
                    EarthGeometry.distanceMeters(latitudeA, longitudeA, latitudeB, longitudeB)
                            .orElseThrow();
            assertEquals(expected, actual, 0.000005, "ordinary distance " + sample);
            assertEquals(
                    actual,
                    EarthGeometry.distanceMeters(latitudeB, longitudeB, latitudeA, longitudeA)
                            .orElseThrow(),
                    0.000005);
        }
    }

    @Test
    void nearlyAntipodalDistancesRetainTheirShortfallFromHalfTheCircumference() {
        double[][] pairs = {
            {12.3, 45.6, -12.2999999, -134.3999999},
            {48.0, -70.0, -47.999999, 110.000001},
            {-61.5, 120.25, 61.50000001, -59.74999999},
            {0.0, 0.0, 0.000001, 179.999999}
        };
        for (double[] pair : pairs) {
            double expected = vectorArcMeters(pair[0], pair[1], pair[2], pair[3]);
            double actual =
                    EarthGeometry.distanceMeters(pair[0], pair[1], pair[2], pair[3]).orElseThrow();
            assertTrue(expected < Math.PI * RADIUS);
            // Five millimetres is generous for double precision on this sphere,
            // while detecting the decimetre error from a haversine rounded to 1.
            assertEquals(expected, actual, 0.005);
        }
    }

    @Test
    void veryShortDistancesStayPositiveAndAgreeWithTheVectorOracle() {
        for (double increment : new double[] {1.0e-7, 1.0e-9, 1.0e-11}) {
            for (double[] start : new double[][] {{0.0, 0.0}, {55.0, 17.0}, {-70.0, -143.0}}) {
                double latitudeB = start[0] + increment;
                double longitudeB = start[1] - increment;
                double expected = vectorArcMeters(start[0], start[1], latitudeB, longitudeB);
                double actual =
                        EarthGeometry.distanceMeters(start[0], start[1], latitudeB, longitudeB)
                                .orElseThrow();
                assertTrue(expected > 0.0);
                assertTrue(actual > 0.0);
                // Cartesian subtraction has an absolute error floor near a
                // nanometre; a 0.1-micrometre tolerance does not hide a lost arc.
                assertEquals(expected, actual, 1.0e-7);
            }
        }
    }

    @Test
    void exactPoleLongitudesIdentifyTheSamePointAndOppositePolesStayAntipodal() {
        double[] longitudes = {-180.0, -91.0, 0.0, 73.0, 180.0};
        for (double pole : new double[] {-90.0, 90.0}) {
            for (double longitudeA : longitudes) {
                for (double longitudeB : longitudes) {
                    assertEquals(
                            0.0,
                            EarthGeometry.distanceMeters(pole, longitudeA, pole, longitudeB)
                                    .orElseThrow());
                    double halfCircumference = Math.PI * RADIUS;
                    assertEquals(
                            halfCircumference,
                            EarthGeometry.distanceMeters(pole, longitudeA, -pole, longitudeB)
                                    .orElseThrow(),
                            halfCircumference * 1.0e-15);
                }
            }
        }
    }

    @Test
    void poleToItsNearestRepresentableLatitudePreservesTheAnalyticMeridianArc() {
        for (double pole : new double[] {-90.0, 90.0}) {
            double neighbor = Math.nextAfter(pole, 0.0);
            double expected = RADIUS * Math.toRadians(Math.abs(pole - neighbor));
            for (double poleLongitude : new double[] {-180.0, -43.0, 0.0, 91.0, 180.0}) {
                for (double neighborLongitude : new double[] {-173.0, 0.0, 119.0}) {
                    double outward =
                            EarthGeometry.distanceMeters(
                                            pole, poleLongitude, neighbor, neighborLongitude)
                                    .orElseThrow();
                    double inward =
                            EarthGeometry.distanceMeters(
                                            neighbor, neighborLongitude, pole, poleLongitude)
                                    .orElseThrow();
                    assertTrue(outward > 0.0);
                    // The difference of the input degrees is exact here. Its
                    // meridian arc needs no vector subtraction or absolute
                    // tolerance that could hide the entire nanometre-scale arc.
                    assertEquals(expected, outward, expected * 1.0e-12);
                    assertEquals(expected, inward, expected * 1.0e-12);
                }
            }
        }
    }

    @Test
    void adjacentRepresentableLatitudesKeepTheirAnalyticMeridianSeparation() {
        for (double latitude : new double[] {-84.0, -70.0, -30.0, 30.0, 55.0, 84.0}) {
            for (double neighbor : new double[] {Math.nextDown(latitude), Math.nextUp(latitude)}) {
                double expected = RADIUS * Math.toRadians(Math.abs(neighbor - latitude));
                for (double longitude : new double[] {-179.0, 0.0, 137.0}) {
                    double actual =
                            EarthGeometry.distanceMeters(latitude, longitude, neighbor, longitude)
                                    .orElseThrow();
                    assertTrue(actual > 0.0);
                    // Arc length along a meridian is exactly R * delta latitude.
                    // Computing the degree difference before radians preserves
                    // information that separately converted angles may lose.
                    assertEquals(expected, actual, expected * 1.0e-12);
                }
            }
        }
    }

    @Test
    void nearPoleLongitudeHalfTurnsUseTheShortArcOverThePole() {
        for (double latitude :
                new double[] {
                    80.0, -80.0, 89.999999, -89.999999, Math.nextDown(90.0), Math.nextUp(-90.0)
                }) {
            double expected = 2.0 * RADIUS * Math.toRadians(90.0 - Math.abs(latitude));
            // Equal-latitude points half a longitude turn apart lie on a single
            // meridian through the nearest pole: central angle = 2 * colatitude.
            assertEquals(
                    expected,
                    EarthGeometry.distanceMeters(latitude, -90.0, latitude, 90.0).orElseThrow(),
                    expected * 1.0e-12);
        }
    }

    @Test
    void pixelGroundScaleMatchesIndependentLocalArcDerivativesAlongBothAxes() {
        for (double latitude : new double[] {-70.0, 0.0, 37.5, 60.0, 84.0}) {
            for (int zoom : new int[] {12, 20}) {
                for (int tileSize : new int[] {256, 512}) {
                    double longitude = 43.0;
                    double projectedStep = 2.0 * Math.PI / (tileSize * (double) (1L << zoom));
                    double longitudeStep = Math.toDegrees(projectedStep);
                    double mercatorY =
                            Math.log(Math.tan(Math.PI / 4.0 + Math.toRadians(latitude) / 2.0));
                    double north = Math.toDegrees(Math.atan(Math.sinh(mercatorY + projectedStep)));
                    double south = Math.toDegrees(Math.atan(Math.sinh(mercatorY - projectedStep)));

                    // Move one projected pixel each way and measure the actual
                    // spherical arc via 3D vectors, rather than recomputing the
                    // implementation's circumference * cos(latitude) scale.
                    double eastWestDerivative =
                            vectorArcMeters(
                                            latitude,
                                            longitude - longitudeStep,
                                            latitude,
                                            longitude + longitudeStep)
                                    / 2.0;
                    double northSouthDerivative =
                            vectorArcMeters(south, longitude, north, longitude) / 2.0;
                    double actual =
                            EarthGeometry.metersPerPixel(latitude, longitude, zoom, tileSize)
                                    .orElseThrow();
                    assertEquals(eastWestDerivative, actual, 0.000001);
                    assertEquals(northSouthDerivative, actual, 0.000001);
                }
            }
        }
    }

    @Test
    void footprintDimensionsAndAreaConvergeToLocalScaleAsProjectedRegionsShrink() {
        for (double latitude : new double[] {40.0, -53.0}) {
            double longitude = 15.0;
            double mercatorY = Math.log(Math.tan(Math.PI / 4.0 + Math.toRadians(latitude) / 2.0));
            double scale = EarthGeometry.metersPerPixel(latitude, longitude, 8, 256).orElseThrow();
            double previousHeightError = Double.POSITIVE_INFINITY;
            double previousWidthError = Double.POSITIVE_INFINITY;
            double previousAreaError = Double.POSITIVE_INFINITY;
            for (int halfPixels : new int[] {2048, 512, 128, 32}) {
                double projectedHalf = 2.0 * Math.PI * halfPixels / 65_536.0;
                double longitudeHalf = Math.toDegrees(projectedHalf);
                var metrics =
                        EarthGeometry.measure(
                                        new GeoBounds(
                                                longitude - longitudeHalf,
                                                Math.toDegrees(
                                                        Math.atan(
                                                                Math.sinh(
                                                                        mercatorY
                                                                                - projectedHalf))),
                                                longitude + longitudeHalf,
                                                Math.toDegrees(
                                                        Math.atan(
                                                                Math.sinh(
                                                                        mercatorY
                                                                                + projectedHalf)))))
                                .orElseThrow();
                double approximateSide = halfPixels * 2.0 * scale;
                double heightError = Math.abs(metrics.northSouthMeters() / approximateSide - 1.0);
                double widthError =
                        Math.abs(metrics.eastWestMetersAtCenterLatitude() / approximateSide - 1.0);
                double areaError =
                        Math.abs(
                                metrics.areaSquareMeters() / (approximateSide * approximateSide)
                                        - 1.0);

                // Local scale is a derivative, not an exact large-footprint
                // measurement. Central regions converge quadratically: reducing
                // their extent fourfold should reduce these errors about 16x.
                assertTrue(heightError < previousHeightError / 8.0);
                assertTrue(widthError < previousWidthError / 8.0);
                assertTrue(areaError < previousAreaError / 8.0);
                if (halfPixels == 2048) {
                    assertTrue(
                            areaError > 0.001,
                            "a large footprint must not be treated as exact local scale");
                }
                previousHeightError = heightError;
                previousWidthError = widthError;
                previousAreaError = areaError;
            }
            assertTrue(previousHeightError < 0.000005);
            assertTrue(previousWidthError < 0.000005);
            assertTrue(previousAreaError < 0.000005);
        }
    }

    @Test
    void degeneratePolarParallelsHaveExactlyZeroWidthHeightAndArea() {
        for (double pole : new double[] {-90.0, 90.0}) {
            for (double[] longitudeSpan : new double[][] {{-180.0, 180.0}, {-17.0, 91.0}}) {
                var metrics =
                        EarthGeometry.measure(
                                        new GeoBounds(
                                                longitudeSpan[0], pole, longitudeSpan[1], pole))
                                .orElseThrow();
                // Every longitude at a pole denotes the same physical point.
                assertEquals(0.0, metrics.northSouthMeters());
                assertEquals(0.0, metrics.eastWestMetersAtCenterLatitude());
                assertEquals(0.0, metrics.areaSquareMeters());
            }
        }
    }

    @Test
    void thinnestRepresentablePolarCapsRetainPositiveAreaAndMidparallelWidth() {
        double southOfNorthPole = Math.nextDown(90.0);
        double deltaColatitude = Math.toRadians(90.0 - southOfNorthPole);
        double sineHalfColatitude = Math.sin(deltaColatitude / 2.0);
        for (double[] longitudeSpan : new double[][] {{-180.0, 180.0}, {-30.0, 30.0}}) {
            double deltaLongitude = Math.toRadians(longitudeSpan[1] - longitudeSpan[0]);
            // A polar cap of angular radius d has area proportional to
            // 1-cos(d) = 2*sin(d/2)^2. This stable cap identity and its midpoint
            // parallel radius are independent of averaging latitude then taking
            // cos(), which loses half the colatitude next to +/-90 degrees.
            double expectedArea =
                    2.0
                            * RADIUS
                            * RADIUS
                            * deltaLongitude
                            * sineHalfColatitude
                            * sineHalfColatitude;
            double expectedWidth = RADIUS * deltaLongitude * sineHalfColatitude;
            double expectedHeight = RADIUS * deltaColatitude;
            for (GeoBounds bounds :
                    new GeoBounds[] {
                        new GeoBounds(longitudeSpan[0], southOfNorthPole, longitudeSpan[1], 90.0),
                        new GeoBounds(longitudeSpan[0], -90.0, longitudeSpan[1], -southOfNorthPole)
                    }) {
                var metrics = EarthGeometry.measure(bounds).orElseThrow();
                assertTrue(metrics.areaSquareMeters() > 0.0);
                assertTrue(metrics.eastWestMetersAtCenterLatitude() > 0.0);
                assertEquals(expectedArea, metrics.areaSquareMeters(), expectedArea * 1.0e-12);
                assertEquals(
                        expectedWidth,
                        metrics.eastWestMetersAtCenterLatitude(),
                        expectedWidth * 1.0e-12);
                assertEquals(expectedHeight, metrics.northSouthMeters(), expectedHeight * 1.0e-12);
            }
        }
    }

    private static double area(double west, double south, double east, double north) {
        return EarthGeometry.measure(new GeoBounds(west, south, east, north))
                .orElseThrow()
                .areaSquareMeters();
    }

    /**
     * The angle between two unit position vectors is atan2(|a cross b|, a dot b). It remains
     * well-conditioned near both zero and pi, without the haversine identity used by the original
     * implementation or any production helper.
     */
    private static double vectorArcMeters(
            double latitudeA, double longitudeA, double latitudeB, double longitudeB) {
        double[] a = unitVector(latitudeA, longitudeA);
        double[] b = unitVector(latitudeB, longitudeB);
        double crossX = a[1] * b[2] - a[2] * b[1];
        double crossY = a[2] * b[0] - a[0] * b[2];
        double crossZ = a[0] * b[1] - a[1] * b[0];
        double crossNorm = Math.hypot(Math.hypot(crossX, crossY), crossZ);
        double dot = a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
        return RADIUS * Math.atan2(crossNorm, dot);
    }

    private static double[] unitVector(double latitude, double longitude) {
        double phi = Math.toRadians(latitude);
        double lambda = Math.toRadians(longitude);
        double parallelRadius = Math.cos(phi);
        return new double[] {
            parallelRadius * Math.cos(lambda), parallelRadius * Math.sin(lambda), Math.sin(phi)
        };
    }
}
