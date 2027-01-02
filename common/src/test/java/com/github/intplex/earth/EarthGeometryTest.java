package com.github.intplex.earth;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.github.intplex.earth.EarthProjection.GeoBounds;

import org.junit.jupiter.api.Test;

import java.util.OptionalDouble;

class EarthGeometryTest {
    private static final double RADIUS = 6_378_137.0;
    private static final double CIRCUMFERENCE = 2.0 * Math.PI * RADIUS;

    @Test
    void geographicTilesUseKnownEquatorialAndMercatorPositions() {
        var wholeWorldCenter = EarthGeometry.geoToTile(0.0, 0.0, 0).orElseThrow();
        assertEquals(0, wholeWorldCenter.tileX());
        assertEquals(0, wholeWorldCenter.tileY());
        assertEquals(0.5, wholeWorldCenter.u());
        assertEquals(0.5, wholeWorldCenter.v());

        var equator = EarthGeometry.geoToTile(0.0, 0.0, 3).orElseThrow();
        assertEquals(3, equator.zoom());
        assertEquals(4, equator.tileX());
        assertEquals(4, equator.tileY());
        assertEquals(0.0, equator.u());
        assertEquals(0.0, equator.v());

        var northwestQuarter = EarthGeometry.geoToTile(66.51326044311186, -90.0, 2).orElseThrow();
        assertEquals(1, northwestQuarter.tileX());
        assertEquals(1, northwestQuarter.tileY());
        assertEquals(0.0, northwestQuarter.u());
        assertEquals(0.0, northwestQuarter.v());
    }

    @Test
    void closedGeographicEndpointsSelectValidEdgeTilesAndOffsets() {
        for (int zoom : new int[] {0, 1, 8, 18, 30}) {
            int last = (1 << zoom) - 1;
            var northwest =
                    EarthGeometry.geoToTile(EarthGeometry.MAX_MERCATOR_LATITUDE, -180.0, zoom)
                            .orElseThrow();
            assertEquals(0, northwest.tileX());
            assertEquals(0, northwest.tileY());
            assertEquals(0.0, northwest.u());
            assertEquals(0.0, northwest.v());

            var southeast =
                    EarthGeometry.geoToTile(-EarthGeometry.MAX_MERCATOR_LATITUDE, 180.0, zoom)
                            .orElseThrow();
            assertEquals(last, southeast.tileX());
            assertEquals(last, southeast.tileY());
            assertEquals(Math.nextDown(1.0), southeast.u());
            assertEquals(Math.nextDown(1.0), southeast.v());
            for (int imageSize : new int[] {256, 512, 1024}) {
                assertEquals(imageSize - 1, (int) Math.floor(southeast.u() * imageSize));
                assertEquals(imageSize - 1, (int) Math.floor(southeast.v() * imageSize));
            }
        }
    }

    @Test
    void tileBoundsAreExactAdjacentFootprintsAndTheirNorthwestEdgesRoundTrip() {
        for (int zoom : new int[] {0, 1, 8, 18, 30}) {
            int count = 1 << zoom;
            for (int tileX : new int[] {0, count / 2, count - 1}) {
                for (int tileY : new int[] {0, count / 2, count - 1}) {
                    GeoBounds bounds = EarthGeometry.tileBounds(zoom, tileX, tileY);
                    assertTrue(bounds.westLongitude() < bounds.eastLongitude());
                    assertTrue(bounds.southLatitude() < bounds.northLatitude());
                    var position =
                            EarthGeometry.geoToTile(
                                            bounds.northLatitude(), bounds.westLongitude(), zoom)
                                    .orElseThrow();
                    assertEquals(tileX, position.tileX());
                    assertEquals(tileY, position.tileY());
                    assertEquals(0.0, position.u());
                    assertEquals(0.0, position.v());
                    if (tileX + 1 < count) {
                        assertEquals(
                                bounds.eastLongitude(),
                                EarthGeometry.tileBounds(zoom, tileX + 1, tileY).westLongitude());
                    }
                    if (tileY + 1 < count) {
                        assertEquals(
                                bounds.southLatitude(),
                                EarthGeometry.tileBounds(zoom, tileX, tileY + 1).northLatitude());
                    }
                }
            }
        }

        GeoBounds world = EarthGeometry.tileBounds(0, 0, 0);
        assertEquals(-180.0, world.westLongitude());
        assertEquals(180.0, world.eastLongitude());
        assertEquals(EarthGeometry.MAX_MERCATOR_LATITUDE, world.northLatitude());
        assertEquals(-EarthGeometry.MAX_MERCATOR_LATITUDE, world.southLatitude());
    }

    @Test
    void exactTileBoundsCoverOnlyTheirOwnTileAtEveryDatasetZoom() {
        for (int zoom = 0; zoom <= 30; zoom++) {
            int count = 1 << zoom;
            for (int x : new int[] {0, count / 2, count - 1}) {
                for (int y : new int[] {0, count / 2, count - 1}) {
                    var range =
                            EarthGeometry.tileRange(EarthGeometry.tileBounds(zoom, x, y), zoom)
                                    .orElseThrow();
                    assertEquals(zoom, range.zoom());
                    assertEquals(x, range.minTileX());
                    assertEquals(y, range.minTileY());
                    assertEquals(x, range.maxTileX());
                    assertEquals(y, range.maxTileY());
                    assertEquals(1L, range.tileCount());
                }
            }
        }
    }

    @Test
    void tileRangesExcludeExactFarEdgesAndCountWithoutEnumeratingTiles() {
        GeoBounds northwest = EarthGeometry.tileBounds(3, 2, 3);
        GeoBounds southeast = EarthGeometry.tileBounds(3, 4, 5);
        GeoBounds rectangle =
                new GeoBounds(
                        northwest.westLongitude(),
                        southeast.southLatitude(),
                        southeast.eastLongitude(),
                        northwest.northLatitude());
        var range = EarthGeometry.tileRange(rectangle, 3).orElseThrow();
        assertEquals(2, range.minTileX());
        assertEquals(3, range.minTileY());
        assertEquals(4, range.maxTileX());
        assertEquals(5, range.maxTileY());
        assertEquals(9L, range.tileCount());

        GeoBounds tile = EarthGeometry.tileBounds(4, 9, 7);
        GeoBounds interior =
                new GeoBounds(
                        (3.0 * tile.westLongitude() + tile.eastLongitude()) / 4.0,
                        (3.0 * tile.southLatitude() + tile.northLatitude()) / 4.0,
                        (tile.westLongitude() + 3.0 * tile.eastLongitude()) / 4.0,
                        (tile.southLatitude() + 3.0 * tile.northLatitude()) / 4.0);
        var interiorRange = EarthGeometry.tileRange(interior, 4).orElseThrow();
        assertEquals(9, interiorRange.minTileX());
        assertEquals(9, interiorRange.maxTileX());
        assertEquals(7, interiorRange.minTileY());
        assertEquals(7, interiorRange.maxTileY());
        assertEquals(1L, interiorRange.tileCount());

        var entireWorld =
                EarthGeometry.tileRange(EarthGeometry.tileBounds(0, 0, 0), 30).orElseThrow();
        assertEquals(0, entireWorld.minTileX());
        assertEquals(0, entireWorld.minTileY());
        assertEquals((1 << 30) - 1, entireWorld.maxTileX());
        assertEquals((1 << 30) - 1, entireWorld.maxTileY());
        assertEquals(1L << 60, entireWorld.tileCount());
    }

    @Test
    void tileRangesRejectEmptyOrNonMercatorFootprintsAndInvalidZooms() {
        for (GeoBounds bounds :
                new GeoBounds[] {
                    new GeoBounds(0.0, 0.0, 0.0, 1.0), new GeoBounds(0.0, 0.0, 1.0, 0.0),
                    new GeoBounds(1.0, 0.0, 0.0, 1.0), new GeoBounds(0.0, 1.0, 1.0, 0.0),
                    new GeoBounds(-180.01, 0.0, 0.0, 1.0), new GeoBounds(0.0, 0.0, 180.01, 1.0),
                    new GeoBounds(0.0, -90.0, 1.0, 0.0), new GeoBounds(0.0, 0.0, 1.0, 90.0),
                    new GeoBounds(Double.NaN, 0.0, 1.0, 1.0),
                            new GeoBounds(0.0, 0.0, 1.0, Double.POSITIVE_INFINITY)
                }) {
            assertTrue(EarthGeometry.tileRange(bounds, 8).isEmpty());
        }
        GeoBounds valid = EarthGeometry.tileBounds(0, 0, 0);
        assertThrows(IllegalArgumentException.class, () -> EarthGeometry.tileRange(valid, -1));
        assertThrows(IllegalArgumentException.class, () -> EarthGeometry.tileRange(valid, 31));
        assertThrows(
                IllegalArgumentException.class,
                () -> EarthGeometry.tileRange(new GeoBounds(1, 1, 0, 0), -1));
        assertThrows(NullPointerException.class, () -> EarthGeometry.tileRange(null, 8));
    }

    @Test
    void immediateTileBoundaryNeighborsKeepTheirSideAndPositiveOffset() {
        for (int zoom : new int[] {1, 8, 30}) {
            int middle = 1 << (zoom - 1);
            var west = EarthGeometry.geoToTile(0.0, Math.nextDown(0.0), zoom).orElseThrow();
            var east = EarthGeometry.geoToTile(0.0, Math.nextUp(0.0), zoom).orElseThrow();
            assertEquals(middle - 1, west.tileX());
            assertEquals(Math.nextDown(1.0), west.u());
            assertEquals(middle, east.tileX());
            assertTrue(east.u() > 0.0);

            var north = EarthGeometry.geoToTile(Math.nextUp(0.0), 0.0, zoom).orElseThrow();
            var south = EarthGeometry.geoToTile(Math.nextDown(0.0), 0.0, zoom).orElseThrow();
            assertEquals(middle - 1, north.tileY());
            assertEquals(Math.nextDown(1.0), north.v());
            assertEquals(middle, south.tileY());
            assertTrue(south.v() > 0.0);
        }
    }

    @Test
    void positiveAreaFootprintsRemainNonemptyWhenProjectionRoundsToAnEdge() {
        GeoBounds[] rectangles = {
            new GeoBounds(0.0, -1.0, Math.nextUp(0.0), 0.0),
            new GeoBounds(Math.nextDown(0.0), -1.0, 0.0, 0.0),
            new GeoBounds(0.0, 0.0, 1.0, Math.nextUp(0.0)),
            new GeoBounds(0.0, Math.nextDown(0.0), 1.0, 0.0)
        };
        int[][] expected = {{1, 1}, {0, 1}, {1, 0}, {1, 1}};
        for (int index = 0; index < rectangles.length; index++) {
            var range = EarthGeometry.tileRange(rectangles[index], 1).orElseThrow();
            assertEquals(expected[index][0], range.minTileX());
            assertEquals(range.minTileX(), range.maxTileX());
            assertEquals(expected[index][1], range.minTileY());
            assertEquals(range.minTileY(), range.maxTileY());
            assertEquals(1L, range.tileCount());
        }
    }

    @Test
    void pixelGroundScaleDependsOnLatitudeZoomAndImageDimensions() {
        assertEquals(RADIUS, EarthGeometry.EARTH_RADIUS_METERS);
        assertEquals(CIRCUMFERENCE, EarthGeometry.EQUATORIAL_CIRCUMFERENCE_METERS);
        double atEquator = EarthGeometry.metersPerPixel(0.0, 0.0, 8, 256).orElseThrow();
        assertEquals(CIRCUMFERENCE / 65_536.0, atEquator, 1.0e-10);
        assertEquals(
                atEquator / 2.0,
                EarthGeometry.metersPerPixel(0.0, 0.0, 9, 256).orElseThrow(),
                1.0e-10);
        assertEquals(
                atEquator / 2.0,
                EarthGeometry.metersPerPixel(0.0, 0.0, 8, 512).orElseThrow(),
                1.0e-10);
        assertEquals(
                atEquator / 2.0,
                EarthGeometry.metersPerPixel(60.0, 170.0, 8, 256).orElseThrow(),
                1.0e-10);
        assertEquals(
                atEquator / 2.0,
                EarthGeometry.metersPerPixel(-60.0, -170.0, 8, 256).orElseThrow(),
                1.0e-10);
        assertEquals(atEquator, EarthGeometry.metersPerPixel(0.0, 180.0, 8, 256).orElseThrow());
        assertTrue(
                EarthGeometry.metersPerPixel(EarthGeometry.MAX_MERCATOR_LATITUDE, 0.0, 30, 1024)
                                .orElseThrow()
                        > 0.0);
    }

    @Test
    void footprintMetricsMeasureTheSphereInsteadOfMultiplyingMidpointDimensions() {
        GeoBounds globe = new GeoBounds(-180.0, -90.0, 180.0, 90.0);
        var world = EarthGeometry.measure(globe).orElseThrow();
        assertEquals(globe, world.bounds());
        assertEquals(Math.PI * RADIUS, world.northSouthMeters(), 1.0e-7);
        assertEquals(CIRCUMFERENCE, world.eastWestMetersAtCenterLatitude(), 1.0e-7);
        assertEquals(4.0 * Math.PI * RADIUS * RADIUS, world.areaSquareMeters(), 1.0);
        assertTrue(
                world.areaSquareMeters()
                        < world.northSouthMeters() * world.eastWestMetersAtCenterLatitude());

        GeoBounds region = new GeoBounds(0.0, 30.0, 90.0, 60.0);
        var measured = EarthGeometry.measure(region).orElseThrow();
        assertEquals(RADIUS * Math.PI / 6.0, measured.northSouthMeters(), 1.0e-8);
        assertEquals(
                RADIUS * Math.PI / 2.0 / Math.sqrt(2.0),
                measured.eastWestMetersAtCenterLatitude(),
                1.0e-8);
        double expectedArea = RADIUS * RADIUS * Math.PI / 2.0 * (Math.sqrt(3.0) / 2.0 - 0.5);
        assertEquals(expectedArea, measured.areaSquareMeters(), expectedArea * 1.0e-14);

        GeoBounds mercatorWorld = EarthGeometry.tileBounds(0, 0, 0);
        double capRadians = Math.toRadians(EarthGeometry.MAX_MERCATOR_LATITUDE);
        assertEquals(
                4.0 * Math.PI * RADIUS * RADIUS * Math.sin(capRadians),
                EarthGeometry.measure(mercatorWorld).orElseThrow().areaSquareMeters(),
                1.0);
    }

    @Test
    void footprintMetricsAllowDegenerateBoundsAndPreserveVeryThinAreas() {
        var point = EarthGeometry.measure(new GeoBounds(10.0, 20.0, 10.0, 20.0)).orElseThrow();
        assertEquals(0.0, point.northSouthMeters());
        assertEquals(0.0, point.eastWestMetersAtCenterLatitude());
        assertEquals(0.0, point.areaSquareMeters());

        var meridian = EarthGeometry.measure(new GeoBounds(10.0, 20.0, 10.0, 30.0)).orElseThrow();
        assertTrue(meridian.northSouthMeters() > 0.0);
        assertEquals(0.0, meridian.areaSquareMeters());

        double south = 85.0;
        double north = Math.nextUp(south);
        var thin = EarthGeometry.measure(new GeoBounds(0.0, south, 0.01, north)).orElseThrow();
        double expectedHeight = RADIUS * Math.toRadians(north - south);
        double expectedArea =
                RADIUS
                        * RADIUS
                        * Math.toRadians(0.01)
                        * Math.toRadians(north - south)
                        * Math.cos(Math.toRadians((north + south) / 2.0));
        assertTrue(thin.areaSquareMeters() > 0.0);
        assertEquals(expectedHeight, thin.northSouthMeters(), expectedHeight * 1.0e-14);
        assertEquals(expectedArea, thin.areaSquareMeters(), expectedArea * 1.0e-14);
    }

    @Test
    void distancesUseShortestGreatCircleArcsIncludingDatelineAndPoles() {
        assertEquals(0.0, EarthGeometry.distanceMeters(12.0, 34.0, 12.0, 34.0).orElseThrow());
        assertEquals(
                Math.PI * RADIUS / 2.0,
                EarthGeometry.distanceMeters(0.0, 0.0, 0.0, 90.0).orElseThrow(),
                1.0e-7);
        assertEquals(
                Math.PI * RADIUS,
                EarthGeometry.distanceMeters(90.0, 0.0, -90.0, 0.0).orElseThrow(),
                1.0e-7);
        assertEquals(
                Math.PI * RADIUS,
                EarthGeometry.distanceMeters(0.0, 0.0, 0.0, 180.0).orElseThrow(),
                1.0e-7);
        assertEquals(
                RADIUS * Math.toRadians(2.0),
                EarthGeometry.distanceMeters(0.0, 179.0, 0.0, -179.0).orElseThrow(),
                1.0e-7);
        assertEquals(
                0.0, EarthGeometry.distanceMeters(90.0, 0.0, 90.0, 180.0).orElseThrow(), 1.0e-8);
        assertEquals(
                0.0, EarthGeometry.distanceMeters(0.0, -180.0, 0.0, 180.0).orElseThrow(), 1.0e-8);

        double oneMeterLatitude = Math.toDegrees(1.0 / RADIUS);
        assertEquals(
                1.0,
                EarthGeometry.distanceMeters(0.0, 0.0, oneMeterLatitude, 0.0).orElseThrow(),
                1.0e-9);
        double outward = EarthGeometry.distanceMeters(48.0, -70.0, -25.0, 120.0).orElseThrow();
        double inward = EarthGeometry.distanceMeters(-25.0, 120.0, 48.0, -70.0).orElseThrow();
        assertEquals(outward, inward, 1.0e-8);
    }

    @Test
    void invalidCoordinatesReturnEmptyWhileInvalidTileConfigurationThrows() {
        for (double[] coordinate :
                new double[][] {
                    {Double.NaN, 0.0},
                    {0.0, Double.NaN},
                    {Double.POSITIVE_INFINITY, 0.0},
                    {0.0, Double.NEGATIVE_INFINITY},
                    {90.0, 0.0},
                    {-90.0, 0.0},
                    {0.0, 180.01},
                    {0.0, -180.01}
                }) {
            assertTrue(EarthGeometry.geoToTile(coordinate[0], coordinate[1], 8).isEmpty());
            assertTrue(
                    EarthGeometry.metersPerPixel(coordinate[0], coordinate[1], 8, 256).isEmpty());
        }
        for (int zoom : new int[] {-1, 31, Integer.MIN_VALUE, Integer.MAX_VALUE}) {
            assertThrows(
                    IllegalArgumentException.class, () -> EarthGeometry.geoToTile(0.0, 0.0, zoom));
            assertThrows(
                    IllegalArgumentException.class, () -> EarthGeometry.tileBounds(zoom, 0, 0));
            assertThrows(
                    IllegalArgumentException.class,
                    () -> EarthGeometry.metersPerPixel(0.0, 0.0, zoom, 256));
        }
        for (int pixels : new int[] {0, -1, Integer.MIN_VALUE}) {
            assertThrows(
                    IllegalArgumentException.class,
                    () -> EarthGeometry.metersPerPixel(0.0, 0.0, 8, pixels));
        }
        for (int[] address :
                new int[][] {
                    {0, -1, 0}, {0, 0, -1}, {0, 1, 0}, {0, 0, 1}, {30, Integer.MAX_VALUE, 0}
                }) {
            assertThrows(
                    IllegalArgumentException.class,
                    () -> EarthGeometry.tileBounds(address[0], address[1], address[2]));
        }
        for (GeoBounds bounds :
                new GeoBounds[] {
                    new GeoBounds(10.0, 0.0, -10.0, 1.0), new GeoBounds(0.0, 10.0, 1.0, 0.0),
                    new GeoBounds(-180.01, 0.0, 0.0, 1.0), new GeoBounds(0.0, 0.0, 180.01, 1.0),
                    new GeoBounds(0.0, -90.01, 1.0, 0.0), new GeoBounds(0.0, 0.0, 1.0, 90.01),
                    new GeoBounds(Double.NaN, 0.0, 1.0, 1.0),
                            new GeoBounds(0.0, 0.0, 1.0, Double.POSITIVE_INFINITY)
                }) {
            assertTrue(EarthGeometry.measure(bounds).isEmpty());
        }
        for (double[] coordinate :
                new double[][] {
                    {91.0, 0.0}, {0.0, 181.0}, {Double.NaN, 0.0}, {0.0, Double.POSITIVE_INFINITY}
                }) {
            OptionalDouble invalidStart =
                    EarthGeometry.distanceMeters(coordinate[0], coordinate[1], 0.0, 0.0);
            OptionalDouble invalidEnd =
                    EarthGeometry.distanceMeters(0.0, 0.0, coordinate[0], coordinate[1]);
            assertFalse(invalidStart.isPresent());
            assertFalse(invalidEnd.isPresent());
        }
        assertTrue(
                EarthGeometry.distanceMeters(89.0, 0.0, 90.0, 0.0).isPresent(),
                "distance supports the globe beyond Mercator coverage");
    }
}
