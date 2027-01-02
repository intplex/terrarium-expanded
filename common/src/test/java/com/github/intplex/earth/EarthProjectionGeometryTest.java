package com.github.intplex.earth;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import org.junit.jupiter.api.Test;

class EarthProjectionGeometryTest {
    @Test
    void geographicTileLookupPreservesLocationsFinerThanMinecraftBlocks() {
        EarthProjection projection = new EarthProjection(8);
        double longitude = 360.0 / (1 << 20);
        var geographicTile = projection.geoToTile(0.0, longitude, 20).orElseThrow();
        var quantizedBlock = projection.geoToBlock(0.0, longitude).orElseThrow();
        var quantizedTile =
                projection.projectToTile(quantizedBlock.x(), quantizedBlock.z(), 20).orElseThrow();

        assertEquals(0, quantizedBlock.x());
        assertEquals(524_289, geographicTile.tileX());
        assertEquals(524_288, quantizedTile.tileX());
        assertNotEquals(geographicTile.tileX(), quantizedTile.tileX());
        assertEquals(0.0, geographicTile.u());
        assertEquals(EarthGeometry.geoToTile(0.0, longitude, 20).orElseThrow(), geographicTile);
        assertEquals(
                EarthGeometry.tileBounds(20, geographicTile.tileX(), geographicTile.tileY()),
                projection.tileBounds(20, geographicTile.tileX(), geographicTile.tileY()));
    }

    @Test
    void exactBlockOriginsKeepTileAddressesAndOffsetsAcrossEveryWorldZoom() {
        for (int worldZoom = 8; worldZoom <= 12; worldZoom++) {
            EarthProjection projection = new EarthProjection(worldZoom);
            int half = projection.blockSpan() / 2;
            int[] coordinates = {
                -half,
                -half + 1,
                -half + 255,
                -14336 * (1 << (worldZoom - 8)),
                -1,
                0,
                1,
                255,
                1024,
                half - 1
            };
            for (int x : coordinates) {
                for (int z : coordinates) {
                    var geographic = projection.blockToGeo(x, z).orElseThrow();
                    for (int datasetZoom : new int[] {0, 7, 8, 18, 30}) {
                        var expected = projection.projectToTile(x, z, datasetZoom).orElseThrow();
                        var actual =
                                projection
                                        .geoToTile(
                                                geographic.latitude(),
                                                geographic.longitude(),
                                                datasetZoom)
                                        .orElseThrow();
                        assertEquals(expected.tileX(), actual.tileX());
                        assertEquals(expected.tileY(), actual.tileY());
                        assertEquals(expected.u(), actual.u());
                        assertEquals(expected.v(), actual.v());
                        assertEquals(
                                (int) Math.floor(expected.u() * 256),
                                (int) Math.floor(actual.u() * 256));
                        assertEquals(
                                (int) Math.floor(expected.v() * 256),
                                (int) Math.floor(actual.v() * 256));
                    }
                }
            }
        }
    }

    @Test
    void originRecognitionTreatsLatitudeAndLongitudeIndependently() {
        EarthProjection projection = new EarthProjection(8);
        var origin = projection.blockToGeo(256, -14336).orElseThrow();
        int zoom = 18;
        int tileCount = 1 << zoom;

        double arbitraryLongitude = -170.123456;
        var mixedLongitude =
                projection.geoToTile(origin.latitude(), arbitraryLongitude, zoom).orElseThrow();
        var originTile = projection.projectToTile(256, -14336, zoom).orElseThrow();
        double longitudePosition = (arbitraryLongitude + 180.0) / 360.0 * tileCount;
        assertEquals((int) Math.floor(longitudePosition), mixedLongitude.tileX());
        assertEquals(longitudePosition - Math.floor(longitudePosition), mixedLongitude.u());
        assertEquals(originTile.tileY(), mixedLongitude.tileY());
        assertEquals(originTile.v(), mixedLongitude.v());

        double arbitraryLatitude = 12.345678;
        var mixedLatitude =
                projection.geoToTile(arbitraryLatitude, origin.longitude(), zoom).orElseThrow();
        double latitudeRadians = Math.toRadians(arbitraryLatitude);
        double latitudePosition =
                (1.0
                                - Math.log(
                                                Math.tan(latitudeRadians)
                                                        + 1.0 / Math.cos(latitudeRadians))
                                        / Math.PI)
                        / 2.0
                        * tileCount;
        assertEquals(originTile.tileX(), mixedLatitude.tileX());
        assertEquals(originTile.u(), mixedLatitude.u());
        assertEquals((int) Math.floor(latitudePosition), mixedLatitude.tileY());
        assertEquals(latitudePosition - Math.floor(latitudePosition), mixedLatitude.v());
    }

    @Test
    void arbitraryBlockRectanglesSupportTenByTenChunkPlatMaps() {
        for (int zoom = 8; zoom <= 12; zoom++) {
            EarthProjection projection = new EarthProjection(zoom);
            assertEquals(256 << zoom, projection.blockSpan());
            var bounds = projection.blockBounds(-80, -80, 80, 80).orElseThrow();
            var northwest = projection.chunkBounds(-5, -5).orElseThrow();
            var southeast = projection.chunkBounds(4, 4).orElseThrow();
            assertEquals(northwest.westLongitude(), bounds.westLongitude());
            assertEquals(northwest.northLatitude(), bounds.northLatitude());
            assertEquals(southeast.eastLongitude(), bounds.eastLongitude());
            assertEquals(southeast.southLatitude(), bounds.southLatitude());

            var footprint = projection.blockFootprint(-80, -80, 80, 80).orElseThrow();
            assertEquals(bounds, footprint.bounds());
            double equatorialBlockMeters =
                    EarthGeometry.EQUATORIAL_CIRCUMFERENCE_METERS / projection.blockSpan();
            assertTrue(footprint.northSouthMeters() > 159.0 * equatorialBlockMeters);
            assertTrue(footprint.northSouthMeters() <= 160.0 * equatorialBlockMeters);
            assertEquals(
                    160.0 * equatorialBlockMeters,
                    footprint.eastWestMetersAtCenterLatitude(),
                    1.0e-8);
            assertTrue(footprint.areaSquareMeters() > Math.pow(159.0 * equatorialBlockMeters, 2));
            assertTrue(footprint.areaSquareMeters() <= Math.pow(160.0 * equatorialBlockMeters, 2));
            assertEquals(EarthGeometry.measure(bounds).orElseThrow(), footprint);

            var chunk = projection.chunkFootprint(-1, -1).orElseThrow();
            assertEquals(projection.chunkBounds(-1, -1).orElseThrow(), chunk.bounds());
            assertEquals(projection.blockFootprint(-16, -16, 0, 0).orElseThrow(), chunk);
        }
    }

    @Test
    void blockRectanglesIncludeTrueOuterEdgesWithoutClippingOrIntegerWrapping() {
        for (int zoom = 8; zoom <= 12; zoom++) {
            EarthProjection projection = new EarthProjection(zoom);
            int half = projection.blockSpan() / 2;
            var world = projection.blockBounds(-half, -half, half, half).orElseThrow();
            assertEquals(EarthGeometry.tileBounds(0, 0, 0), world);
            var southeast = projection.blockBounds(half - 1, half - 1, half, half).orElseThrow();
            assertEquals(180.0, southeast.eastLongitude());
            assertEquals(-EarthGeometry.MAX_MERCATOR_LATITUDE, southeast.southLatitude());

            assertTrue(projection.blockBounds(-half - 1, 0, 0, 1).isEmpty());
            assertTrue(projection.blockBounds(0, 0, half + 1, 1).isEmpty());
            assertTrue(projection.blockBounds(0, -half - 1, 1, 0).isEmpty());
            assertTrue(projection.blockBounds(0, 0, 1, half + 1).isEmpty());
            assertTrue(
                    projection.blockBounds(Integer.MIN_VALUE, 0, Integer.MAX_VALUE, 1).isEmpty());
            assertTrue(
                    projection
                            .blockFootprint(Integer.MIN_VALUE, 0, Integer.MAX_VALUE, 1)
                            .isEmpty());
            assertTrue(projection.chunkFootprint(Integer.MAX_VALUE, 0).isEmpty());
            assertTrue(projection.chunkFootprint(0, Integer.MIN_VALUE).isEmpty());
        }
        EarthProjection projection = new EarthProjection(8);
        for (int[] rectangle :
                new int[][] {{0, 0, 0, 1}, {0, 0, 1, 0}, {1, 0, 0, 1}, {0, 1, 1, 0}}) {
            assertThrows(
                    IllegalArgumentException.class,
                    () ->
                            projection.blockBounds(
                                    rectangle[0], rectangle[1], rectangle[2], rectangle[3]));
            assertThrows(
                    IllegalArgumentException.class,
                    () ->
                            projection.blockFootprint(
                                    rectangle[0], rectangle[1], rectangle[2], rectangle[3]));
        }
    }

    @Test
    void localBlockGroundScaleUsesBoundWorldZoomAndActualLatitude() {
        for (int zoom = 8; zoom <= 12; zoom++) {
            EarthProjection projection = new EarthProjection(zoom);
            double equatorialBlockMeters =
                    EarthGeometry.EQUATORIAL_CIRCUMFERENCE_METERS / projection.blockSpan();
            assertEquals(
                    equatorialBlockMeters,
                    projection.metersPerBlockAtGeo(0.0, 0.0).orElseThrow(),
                    1.0e-10);
            assertEquals(
                    equatorialBlockMeters / 2.0,
                    projection.metersPerBlockAtGeo(60.0, 30.0).orElseThrow(),
                    1.0e-10);
            assertEquals(
                    equatorialBlockMeters,
                    projection.metersPerBlockAtBlock(0, 0).orElseThrow(),
                    1.0e-10);

            var northernBlock = projection.geoToBlock(60.0, 30.0).orElseThrow();
            var actualGeographic =
                    projection.blockToGeo(northernBlock.x(), northernBlock.z()).orElseThrow();
            double atBlock =
                    projection
                            .metersPerBlockAtBlock(northernBlock.x(), northernBlock.z())
                            .orElseThrow();
            assertEquals(
                    projection
                            .metersPerBlockAtGeo(
                                    actualGeographic.latitude(), actualGeographic.longitude())
                            .orElseThrow(),
                    atBlock);
            assertTrue(atBlock < equatorialBlockMeters);
            assertTrue(projection.metersPerBlockAtGeo(90.0, 0.0).isEmpty());
            assertTrue(projection.metersPerBlockAtGeo(0.0, 181.0).isEmpty());
            assertTrue(projection.metersPerBlockAtBlock(projection.blockSpan() / 2, 0).isEmpty());
            assertTrue(
                    projection
                            .metersPerBlockAtBlock(Integer.MIN_VALUE, Integer.MAX_VALUE)
                            .isEmpty());
        }
    }
}
