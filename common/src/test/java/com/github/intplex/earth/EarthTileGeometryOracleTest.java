package com.github.intplex.earth;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.github.intplex.earth.EarthProjection.GeoBounds;
import com.github.intplex.earth.EarthProjection.WebMercatorTilePosition;

import org.junit.jupiter.api.Test;

import java.util.ArrayList;
import java.util.List;
import java.util.Random;

class EarthTileGeometryOracleTest {
    private static final int[] IMAGE_SIZES = {
        1, 3, 7, 255, 256, 511, 1024, 4097, Integer.MAX_VALUE
    };

    @Test
    void publishedHachikoFixtureHasTheDocumentedTileAndPixel() {
        // Published worked example, including coordinates and rounded pixel offsets:
        // https://wiki.openstreetmap.org/wiki/Slippy_map_tilenames#Example:_Convert_a_GPS_coordinate_to_a_pixel_position_in_a_Web_Mercator_tile
        var point = EarthGeometry.geoToTile(35.6590699, 139.7006793, 18).orElseThrow();

        assertEquals(18, point.zoom());
        assertEquals(232798, point.tileX());
        assertEquals(103246, point.tileY());
        assertEquals(238, pixel(point.u(), 256));
        assertEquals(105, pixel(point.v(), 256));
        // The source publishes these offsets rounded to one decimal place.
        assertEquals(238.1, point.u() * 256, 0.05);
        assertEquals(105.1, point.v() * 256, 0.05);
    }

    @Test
    void worldOriginsAndTheirPixelsMatchAnIntegerRatioOracleAtEveryZoom() {
        Random random = new Random(0x542049A1L);
        for (int worldZoom = 8; worldZoom <= 12; worldZoom++) {
            EarthProjection projection = new EarthProjection(worldZoom);
            int span = projection.blockSpan();
            int halfSpan = span / 2;
            int[][] fixed = {
                {0, 0},
                {span - 1, span - 1},
                {0, span - 1},
                {span - 1, 0},
                {halfSpan, halfSpan},
                {halfSpan - 1, halfSpan - 1},
                {halfSpan + 1, halfSpan + 1},
                {255, 256},
                {256, 255},
                {span - 256, span - 257}
            };
            for (int sample = 0; sample < fixed.length + 32; sample++) {
                int globalX = sample < fixed.length ? fixed[sample][0] : random.nextInt(span);
                int globalY = sample < fixed.length ? fixed[sample][1] : random.nextInt(span);
                int blockX = globalX - halfSpan;
                int blockZ = globalY - halfSpan;
                var location = projection.blockToGeo(blockX, blockZ).orElseThrow();
                for (int datasetZoom = 0; datasetZoom <= 30; datasetZoom++) {
                    long tileCount = 1L << datasetZoom;
                    long numeratorX = globalX * tileCount;
                    long numeratorY = globalY * tileCount;
                    long remainderX = numeratorX % span;
                    long remainderY = numeratorY % span;
                    var expected =
                            new WebMercatorTilePosition(
                                    datasetZoom,
                                    (int) (numeratorX / span),
                                    (int) (numeratorY / span),
                                    remainderX / (double) span,
                                    remainderY / (double) span);
                    var direct =
                            projection.projectToTile(blockX, blockZ, datasetZoom).orElseThrow();
                    var geographic =
                            projection
                                    .geoToTile(
                                            location.latitude(), location.longitude(), datasetZoom)
                                    .orElseThrow();
                    assertEquals(expected, direct, "integer block-to-tile oracle");
                    assertEquals(
                            expected,
                            geographic,
                            "captured world grid must preserve exact block-origin offsets");
                    for (int imageSize : IMAGE_SIZES) {
                        assertEquals(
                                (int) (remainderX * imageSize / span),
                                pixel(geographic.u(), imageSize));
                        assertEquals(
                                (int) (remainderY * imageSize / span),
                                pixel(geographic.v(), imageSize));
                    }
                }
            }
        }
    }

    @Test
    void lowZoomRangesEqualTheTilesWithPositiveGeographicIntersection() {
        Random random = new Random(0xA731208CL);
        for (int zoom = 0; zoom <= 4; zoom++) {
            int count = 1 << zoom;
            GeoBounds[][] tiles = new GeoBounds[count][count];
            for (int x = 0; x < count; x++) {
                for (int y = 0; y < count; y++) {
                    tiles[x][y] = EarthGeometry.tileBounds(zoom, x, y);
                }
            }
            List<GeoBounds> rectangles =
                    new ArrayList<>(
                            List.of(
                                    EarthGeometry.tileBounds(0, 0, 0),
                                    new GeoBounds(-1, -1, 1, 1),
                                    new GeoBounds(-30, -10, 20, 45),
                                    new GeoBounds(139.69, 35.65, 139.71, 35.67),
                                    new GeoBounds(-179.999, -80, -179.5, -79.9)));
            for (int sample = 0; sample < 32; sample++) {
                double longitudeA = -179 + random.nextDouble() * 358;
                double longitudeB = -179 + random.nextDouble() * 358;
                double latitudeA = -80 + random.nextDouble() * 160;
                double latitudeB = -80 + random.nextDouble() * 160;
                rectangles.add(
                        new GeoBounds(
                                Math.min(longitudeA, longitudeB), Math.min(latitudeA, latitudeB),
                                Math.max(longitudeA, longitudeB), Math.max(latitudeA, latitudeB)));
            }
            if (zoom >= 2) {
                GeoBounds nonzeroEdge = tiles[count / 4][count / 4];
                rectangles.addAll(
                        sliversAt(nonzeroEdge.westLongitude(), nonzeroEdge.northLatitude()));
            }
            for (GeoBounds rectangle : rectangles) {
                assertRangeEqualsIntersectionOracle(rectangle, zoom, tiles);
            }
        }
    }

    @Test
    void highZoomCanonicalEdgesAndTheirImmediateNeighborsChooseTheCorrectSide() {
        Random random = new Random(0x7192AB45L);
        for (int zoom : new int[] {1, 8, 18, 25, 30}) {
            int count = 1 << zoom;
            for (int sample = 0; sample < 32; sample++) {
                int x = 1 + random.nextInt(count - 1);
                int y = 1 + random.nextInt(count - 1);
                GeoBounds tile = EarthGeometry.tileBounds(zoom, x, y);
                double longitude = tile.westLongitude();
                double latitude = tile.northLatitude();

                assertAxisBoundary(
                        x,
                        EarthGeometry.geoToTile(0, Math.nextDown(longitude), zoom).orElseThrow(),
                        true,
                        -1);
                assertAxisBoundary(
                        x, EarthGeometry.geoToTile(0, longitude, zoom).orElseThrow(), true, 0);
                assertAxisBoundary(
                        x,
                        EarthGeometry.geoToTile(0, Math.nextUp(longitude), zoom).orElseThrow(),
                        true,
                        1);
                assertAxisBoundary(
                        y,
                        EarthGeometry.geoToTile(Math.nextUp(latitude), 0, zoom).orElseThrow(),
                        false,
                        -1);
                assertAxisBoundary(
                        y, EarthGeometry.geoToTile(latitude, 0, zoom).orElseThrow(), false, 0);
                assertAxisBoundary(
                        y,
                        EarthGeometry.geoToTile(Math.nextDown(latitude), 0, zoom).orElseThrow(),
                        false,
                        1);

                GeoBounds crossingBothEdges =
                        new GeoBounds(
                                Math.nextDown(longitude),
                                Math.nextDown(latitude),
                                Math.nextUp(longitude),
                                Math.nextUp(latitude));
                assertRange(
                        EarthGeometry.tileRange(crossingBothEdges, zoom).orElseThrow(),
                        x - 1,
                        y - 1,
                        x,
                        y,
                        4);

                for (int index = 0; index < 4; index++) {
                    var range =
                            EarthGeometry.tileRange(sliversAt(longitude, latitude).get(index), zoom)
                                    .orElseThrow();
                    if (index == 0 || index == 1) {
                        int expectedX = index == 0 ? x : x - 1;
                        assertEquals(expectedX, range.minTileX());
                        assertEquals(expectedX, range.maxTileX());
                    } else {
                        int expectedY = index == 2 ? y - 1 : y;
                        assertEquals(expectedY, range.minTileY());
                        assertEquals(expectedY, range.maxTileY());
                    }
                    assertTrue(range.tileCount() > 0);
                }
            }
        }
    }

    @Test
    void closedDatelineEndpointsAndArbitraryImageDimensionsAlwaysSelectValidPixels() {
        Random random = new Random(0x10CF17B3L);
        for (int zoom = 0; zoom <= 30; zoom++) {
            int count = 1 << zoom;
            for (int sample = 0; sample < 24; sample++) {
                double latitude = -85 + random.nextDouble() * 170;
                double longitude = -180 + random.nextDouble() * 360;
                assertValidPixels(EarthGeometry.geoToTile(latitude, longitude, zoom).orElseThrow());
            }
            for (double latitude :
                    new double[] {
                        -EarthGeometry.MAX_MERCATOR_LATITUDE, 0, EarthGeometry.MAX_MERCATOR_LATITUDE
                    }) {
                var west = EarthGeometry.geoToTile(latitude, -180, zoom).orElseThrow();
                var east = EarthGeometry.geoToTile(latitude, 180, zoom).orElseThrow();
                assertEquals(0, west.tileX());
                assertEquals(0.0, west.u());
                assertEquals(count - 1, east.tileX());
                assertEquals(Math.nextDown(1.0), east.u());
                assertValidPixels(west);
                assertValidPixels(east);
                for (int imageSize : IMAGE_SIZES) {
                    assertEquals(0, pixel(west.u(), imageSize));
                    assertEquals(imageSize - 1, pixel(east.u(), imageSize));
                }
            }
        }
    }

    private static List<GeoBounds> sliversAt(double longitude, double latitude) {
        return List.of(
                new GeoBounds(longitude, -1, Math.nextUp(longitude), 1),
                new GeoBounds(Math.nextDown(longitude), -1, longitude, 1),
                new GeoBounds(-1, latitude, 1, Math.nextUp(latitude)),
                new GeoBounds(-1, Math.nextDown(latitude), 1, latitude));
    }

    private static void assertRangeEqualsIntersectionOracle(
            GeoBounds rectangle, int zoom, GeoBounds[][] tiles) {
        var range = EarthGeometry.tileRange(rectangle, zoom).orElseThrow();
        assertEquals(zoom, range.zoom());
        long intersectingTiles = 0;
        for (int x = 0; x < tiles.length; x++) {
            for (int y = 0; y < tiles[x].length; y++) {
                GeoBounds tile = tiles[x][y];
                // Positive interval overlap tests geometric coverage without
                // reproducing Mercator projection, flooring, or tileRange logic.
                boolean intersects =
                        Math.max(rectangle.westLongitude(), tile.westLongitude())
                                        < Math.min(rectangle.eastLongitude(), tile.eastLongitude())
                                && Math.max(rectangle.southLatitude(), tile.southLatitude())
                                        < Math.min(rectangle.northLatitude(), tile.northLatitude());
                boolean inReturnedRange =
                        x >= range.minTileX()
                                && x <= range.maxTileX()
                                && y >= range.minTileY()
                                && y <= range.maxTileY();
                assertEquals(
                        intersects,
                        inReturnedRange,
                        "zoom=" + zoom + " rectangle=" + rectangle + " tile=(" + x + "," + y + ")");
                if (intersects) {
                    intersectingTiles++;
                }
            }
        }
        assertTrue(intersectingTiles > 0);
        assertEquals(intersectingTiles, range.tileCount());
    }

    private static void assertAxisBoundary(
            int edgeIndex, WebMercatorTilePosition point, boolean horizontal, int side) {
        int expectedTile = side < 0 ? edgeIndex - 1 : edgeIndex;
        assertEquals(expectedTile, horizontal ? point.tileX() : point.tileY());
        double offset = horizontal ? point.u() : point.v();
        if (side == 0) {
            assertEquals(0.0, offset);
        } else {
            assertTrue(
                    offset > 0 && offset < 1,
                    "noncanonical points are strictly inside their owning tile");
        }
        assertValidPixels(point);
    }

    private static void assertValidPixels(WebMercatorTilePosition point) {
        long count = 1L << point.zoom();
        assertTrue(point.tileX() >= 0 && point.tileX() < count);
        assertTrue(point.tileY() >= 0 && point.tileY() < count);
        assertTrue(point.u() >= 0 && point.u() < 1);
        assertTrue(point.v() >= 0 && point.v() < 1);
        for (int imageSize : IMAGE_SIZES) {
            assertTrue(pixel(point.u(), imageSize) >= 0 && pixel(point.u(), imageSize) < imageSize);
            assertTrue(pixel(point.v(), imageSize) >= 0 && pixel(point.v(), imageSize) < imageSize);
        }
    }

    private static void assertRange(
            EarthGeometry.TileRange range, int minX, int minY, int maxX, int maxY, long count) {
        assertEquals(minX, range.minTileX());
        assertEquals(minY, range.minTileY());
        assertEquals(maxX, range.maxTileX());
        assertEquals(maxY, range.maxTileY());
        assertEquals(count, range.tileCount());
    }

    private static int pixel(double offset, int imageSize) {
        return (int) Math.floor(offset * imageSize);
    }
}
