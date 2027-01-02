package com.github.intplex.earth.terrain;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.github.intplex.earth.EarthGenConfig;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.io.IOException;
import java.io.StringReader;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Map;
import java.util.OptionalInt;
import java.util.Set;

class BadTerrainTileRegistryTest {
    @AfterEach
    void tearDown() {
        BadTerrainTileRegistry.resetForTesting();
    }

    @Test
    void parseMappingsGeoJsonParsesPolygonAndMultiPolygon() {
        String geoJson =
                featureCollection(
                        polygonFeature(9, 10, 10, tilePolygonCoordinates(10, 100, 200)),
                        multiPolygonFeature(
                                9,
                                10,
                                10,
                                tilePolygonCoordinates(10, 101, 200),
                                tilePolygonCoordinates(10, 102, 200)));

        Map<BadTerrainTileRegistry.TargetTile, Integer> mappings =
                BadTerrainTileRegistry.parseMappingsGeoJson(new StringReader(geoJson));

        assertEquals(3, mappings.size());
        assertEquals(
                9, mappings.get(new BadTerrainTileRegistry.TargetTile(10, new TileKey(100, 200))));
        assertEquals(
                9, mappings.get(new BadTerrainTileRegistry.TargetTile(10, new TileKey(101, 200))));
        assertEquals(
                9, mappings.get(new BadTerrainTileRegistry.TargetTile(10, new TileKey(102, 200))));
    }

    @Test
    void parseMappingsGeoJsonAppliesDefaultZoomRange() {
        String geoJson =
                featureCollection(
                        polygonFeature(8, null, null, tilePolygonCoordinates(9, 306, 200)));

        Map<BadTerrainTileRegistry.TargetTile, Integer> mappings =
                BadTerrainTileRegistry.parseMappingsGeoJson(new StringReader(geoJson));

        for (int zoom = 9; zoom <= EarthGenConfig.MAX_ZOOM; zoom++) {
            int currentZoom = zoom;
            boolean hasZoomEntry =
                    mappings.keySet().stream().anyMatch(tile -> tile.targetZoom() == currentZoom);
            assertTrue(hasZoomEntry, "expected at least one mapping at target zoom " + zoom);
        }
        boolean hasUnsupportedZoom =
                mappings.keySet().stream().anyMatch(tile -> tile.targetZoom() < 9);
        assertTrue(!hasUnsupportedZoom);
    }

    @Test
    void parseMappingsGeoJsonRejectsInvalidZoomRelationship() {
        String geoJson =
                featureCollection(polygonFeature(9, 9, 9, tilePolygonCoordinates(9, 306, 200)));

        IllegalStateException exception =
                assertThrows(
                        IllegalStateException.class,
                        () ->
                                BadTerrainTileRegistry.parseMappingsGeoJson(
                                        new StringReader(geoJson)));
        assertTrue(exception.getMessage().contains("source_zoom < min_target_zoom"));
    }

    @Test
    void parseMappingsGeoJsonRejectsAntimeridianCrossing() {
        String geoJson =
                """
                {
                  "type": "FeatureCollection",
                  "features": [
                    {
                      "type": "Feature",
                      "properties": { "source_zoom": 8, "min_target_zoom": 9, "max_target_zoom": 9 },
                      "geometry": {
                        "type": "Polygon",
                        "coordinates": [
                          [[179.0, 10.0], [-179.0, 10.0], [-179.0, 9.0], [179.0, 9.0], [179.0, 10.0]]
                        ]
                      }
                    }
                  ]
                }
                """;

        IllegalStateException exception =
                assertThrows(
                        IllegalStateException.class,
                        () ->
                                BadTerrainTileRegistry.parseMappingsGeoJson(
                                        new StringReader(geoJson)));
        assertTrue(exception.getMessage().contains("antimeridian"));
    }

    @Test
    void parseMappingsGeoJsonOverlapUsesLowerSourceZoom() {
        String tilePolygon = tilePolygonCoordinates(10, 612, 400);
        String geoJson =
                featureCollection(
                        polygonFeature(9, 10, 10, tilePolygon),
                        polygonFeature(8, 10, 10, tilePolygon));

        Map<BadTerrainTileRegistry.TargetTile, Integer> mappings =
                BadTerrainTileRegistry.parseMappingsGeoJson(new StringReader(geoJson));

        assertEquals(
                8, mappings.get(new BadTerrainTileRegistry.TargetTile(10, new TileKey(612, 400))));
    }

    @Test
    void loadMappingsForTestingSupportsBundledOnly() {
        String bundled =
                featureCollection(polygonFeature(8, 9, 9, tilePolygonCoordinates(9, 306, 200)));

        Map<BadTerrainTileRegistry.TargetTile, Integer> mappings =
                BadTerrainTileRegistry.loadMappingsForTesting(bundled, null);

        assertEquals(1, mappings.size());
        assertEquals(
                8, mappings.get(new BadTerrainTileRegistry.TargetTile(9, new TileKey(306, 200))));
    }

    @Test
    void loadMappingsForTestingMergesExternalRules() {
        String bundled =
                featureCollection(polygonFeature(9, 10, 10, tilePolygonCoordinates(10, 612, 400)));
        String external =
                featureCollection(
                        polygonFeature(8, 10, 10, tilePolygonCoordinates(10, 612, 400)),
                        polygonFeature(8, 10, 10, tilePolygonCoordinates(10, 613, 400)));

        Map<BadTerrainTileRegistry.TargetTile, Integer> mappings =
                BadTerrainTileRegistry.loadMappingsForTesting(bundled, external);

        assertEquals(2, mappings.size());
        assertEquals(
                8, mappings.get(new BadTerrainTileRegistry.TargetTile(10, new TileKey(612, 400))));
        assertEquals(
                8, mappings.get(new BadTerrainTileRegistry.TargetTile(10, new TileKey(613, 400))));
    }

    @Test
    void loadMappingsForTestingIgnoresInvalidExternalFile() {
        String bundled =
                featureCollection(polygonFeature(8, 9, 9, tilePolygonCoordinates(9, 306, 200)));
        String invalidExternal = "{ not valid json";

        Map<BadTerrainTileRegistry.TargetTile, Integer> mappings =
                BadTerrainTileRegistry.loadMappingsForTesting(bundled, invalidExternal);

        assertEquals(1, mappings.size());
        assertEquals(
                8, mappings.get(new BadTerrainTileRegistry.TargetTile(9, new TileKey(306, 200))));
    }

    @Test
    void loadMappingsForTestingRejectsInvalidBundledFile() {
        IllegalStateException exception =
                assertThrows(
                        IllegalStateException.class,
                        () ->
                                BadTerrainTileRegistry.loadMappingsForTesting(
                                        "{ not valid json", null));
        assertTrue(exception.getMessage().contains("Failed parsing GeoJSON"));
    }

    @Test
    void startupValidationIsLazyAndResolvesKnownBundledOverrides(@TempDir Path tempDir)
            throws IOException {
        Path gameDir = prepareGameDir(tempDir);
        BadTerrainTileRegistry.initialize(gameDir);
        BadTerrainTileRegistry.validateStartupRegistry();

        assertEquals(0, BadTerrainTileRegistry.memoizedTargetTileCountForTesting());
        assertEquals(Set.of(6, 7), BadTerrainTileRegistry.sourceZoomsForTargetZoom(8));
        assertEquals(Set.of(6, 7, 8), BadTerrainTileRegistry.sourceZoomsForTargetZoom(9));
        assertEquals(Set.of(6, 7, 8), BadTerrainTileRegistry.sourceZoomsForTargetZoom(10));
        assertEquals(Set.of(6, 7, 8), BadTerrainTileRegistry.sourceZoomsForTargetZoom(11));
        assertEquals(Set.of(6, 7), BadTerrainTileRegistry.sourceZoomsForTargetZoom(12));

        OptionalInt sourceZoom = BadTerrainTileRegistry.sourceZoomFor(9, new TileKey(306, 200));
        assertTrue(sourceZoom.isPresent());
        assertEquals(8, sourceZoom.orElseThrow());
        assertEquals(1, BadTerrainTileRegistry.memoizedTargetTileCountForTesting());
    }

    @Test
    void sourceZoomForMemoizesMisses(@TempDir Path tempDir) throws IOException {
        Path gameDir = prepareGameDir(tempDir);
        BadTerrainTileRegistry.initialize(gameDir);
        BadTerrainTileRegistry.validateStartupRegistry();

        assertTrue(BadTerrainTileRegistry.sourceZoomFor(9, new TileKey(0, 0)).isEmpty());
        assertEquals(1, BadTerrainTileRegistry.memoizedTargetTileCountForTesting());
        assertTrue(BadTerrainTileRegistry.sourceZoomFor(9, new TileKey(0, 0)).isEmpty());
        assertEquals(1, BadTerrainTileRegistry.memoizedTargetTileCountForTesting());
    }

    @Test
    void arcticOverrideSupportsAllWorldScalesAndSurvivesCacheReload(@TempDir Path tempDir)
            throws IOException {
        BadTerrainTileRegistry.initialize(prepareGameDir(tempDir));
        for (int zoom = 8; zoom <= 12; zoom++) {
            var point = EarthGenConfig.geoToBlock(73.0, -98.0, zoom).orElseThrow();
            TileKey tile =
                    EarthGenConfig.projectBlockToTerrainTile(point.x(), point.z(), zoom)
                            .orElseThrow()
                            .tileKey();
            assertEquals(7, BadTerrainTileRegistry.sourceZoomFor(zoom, tile).orElseThrow());
            assertEquals(
                    6,
                    BadTerrainTileRegistry.coastlineSourceZoomFor(zoom, point.x(), point.z())
                            .orElseThrow());
        }
        BadTerrainTileRegistry.flushCacheForTesting();
        BadTerrainTileRegistry.resetForTesting();
        BadTerrainTileRegistry.initialize(prepareGameDir(tempDir));
        BadTerrainTileRegistry.validateStartupRegistry();
        assertEquals(5, BadTerrainTileRegistry.memoizedTargetTileCountForTesting());
        var point = EarthGenConfig.geoToBlock(73.0, -98.0, 8).orElseThrow();
        TileKey tile =
                EarthGenConfig.projectBlockToTerrainTile(point.x(), point.z(), 8)
                        .orElseThrow()
                        .tileKey();
        assertEquals(7, BadTerrainTileRegistry.sourceZoomFor(8, tile).orElseThrow());
        assertEquals(
                6,
                BadTerrainTileRegistry.coastlineSourceZoomFor(8, point.x(), point.z())
                        .orElseThrow());
    }

    @Test
    void arcticOffshoreCoverageIncludesPlateausAndBothSidesOfFormerClipEdges(@TempDir Path tempDir)
            throws IOException {
        BadTerrainTileRegistry.initialize(prepareGameDir(tempDir));
        int[][] centers = {{-13308, -29503}, {-11787, -26759}, {-12459, -25504}};
        for (int zoom = 8; zoom <= 12; zoom++) {
            int scale = 1 << (zoom - 8);
            for (int[] center : centers) {
                for (int dz = -256; dz <= 256; dz += 64) {
                    for (int dx = -256; dx <= 256; dx += 64) {
                        int x = (center[0] + dx) * scale, z = (center[1] + dz) * scale;
                        assertEquals(
                                6,
                                BadTerrainTileRegistry.coastlineSourceZoomFor(zoom, x, z)
                                        .orElseThrow(),
                                "Offshore coverage must not stop at a former hand-traced edge: zoom="
                                        + zoom
                                        + " x="
                                        + x
                                        + " z="
                                        + z);
                    }
                }
            }
        }
    }

    @Test
    void arcticEnvelopeKeepsExplicitOuterLimitsAndOtherBathymetryRules(@TempDir Path tempDir)
            throws IOException {
        BadTerrainTileRegistry.initialize(prepareGameDir(tempDir));
        double[][] inside = {
            {75, -144.9},
            {75, -45.1},
            {75, -44.9},
            {65.1, -90},
            {85, -90},
            {73, -98},
            {59.8, -43.9},
            {64, -51.7},
            {70.5, -22},
            {75, -11.3},
            {83.6, -32},
            {83.10, -74.23},
            {80.638, -66.823}
        }; // Ward Hunt and Franklin islands remain mask-controlled.
        double[][] outside = {
            {75, -145.1},
            {75, -11.2},
            {64.9, -90},
            {85.051, -90},
            {45, -62},
            {58.9, -44},
            {65.5, -24.5},
            {66.5, -22},
            {62, -61}
        };
        for (int zoom = 8; zoom <= 12; zoom++) {
            // The old 45°W boundary split two adjacent ice-sheet columns at zoom 8.
            int scale = 1 << (zoom - 8);
            for (int x : new int[] {-8192 * scale - 1, -8192 * scale}) {
                assertEquals(
                        6,
                        BadTerrainTileRegistry.coastlineSourceZoomFor(zoom, x, -22784 * scale)
                                .orElseThrow());
            }
            for (double[] coordinates : inside) {
                var point =
                        EarthGenConfig.geoToBlock(coordinates[0], coordinates[1], zoom)
                                .orElseThrow();
                assertEquals(
                        6,
                        BadTerrainTileRegistry.coastlineSourceZoomFor(zoom, point.x(), point.z())
                                .orElseThrow());
            }
            for (double[] coordinates : outside) {
                var point =
                        EarthGenConfig.geoToBlock(coordinates[0], coordinates[1], zoom)
                                .orElseThrow();
                assertTrue(
                        BadTerrainTileRegistry.coastlineSourceZoomFor(zoom, point.x(), point.z())
                                .isEmpty());
            }
        }
        assertEquals(
                8, BadTerrainTileRegistry.sourceZoomFor(9, new TileKey(306, 200)).orElseThrow());
        var eastCoast = EarthGenConfig.geoToBlock(45.5, -62.0, 8).orElseThrow();
        TileKey tile =
                EarthGenConfig.projectBlockToTerrainTile(eastCoast.x(), eastCoast.z(), 8)
                        .orElseThrow()
                        .tileKey();
        assertEquals(7, BadTerrainTileRegistry.sourceZoomFor(8, tile).orElseThrow());
    }

    @Test
    void externalZoomSevenRuleOverridesBundledZoomEightInRuntimeIndex(@TempDir Path tempDir)
            throws IOException {
        Path gameDir = prepareGameDir(tempDir);
        Files.writeString(
                gameDir.resolve("config").resolve(BadTerrainTileRegistry.EXTERNAL_CONFIG_FILE_NAME),
                featureCollection(polygonFeature(7, 9, 9, tilePolygonCoordinates(9, 306, 200))),
                StandardCharsets.UTF_8);
        BadTerrainTileRegistry.initialize(gameDir);
        assertEquals(
                7, BadTerrainTileRegistry.sourceZoomFor(9, new TileKey(306, 200)).orElseThrow());
    }

    @Test
    void sourceZoomSixDoesNotPermitUnsupportedWorldZoomsOrUnverifiedSources() {
        assertThrows(
                IllegalStateException.class,
                () ->
                        BadTerrainTileRegistry.parseMappingsGeoJson(
                                new StringReader(
                                        featureCollection(
                                                polygonFeature(
                                                        5,
                                                        8,
                                                        8,
                                                        tilePolygonCoordinates(8, 59, 50))))));
        assertThrows(
                IllegalStateException.class,
                () ->
                        BadTerrainTileRegistry.parseMappingsGeoJson(
                                new StringReader(
                                        featureCollection(
                                                polygonFeature(
                                                        7,
                                                        7,
                                                        8,
                                                        tilePolygonCoordinates(8, 59, 50))))));
        assertThrows(IllegalArgumentException.class, () -> EarthGenConfig.validateZoom(7));
    }

    @Test
    void coastlineUsesExactFootprintAndConfiguredZoomWithoutChangingTileDefaults(
            @TempDir Path tempDir) throws IOException {
        Path gameDir = prepareGameDir(tempDir);
        String feature =
                namedFeature(
                        "osm_coastline",
                        "{\"source_zoom\":7,\"min_target_zoom\":9,\"max_target_zoom\":9}");
        Files.writeString(
                gameDir.resolve("config").resolve(BadTerrainTileRegistry.EXTERNAL_CONFIG_FILE_NAME),
                featureCollection(feature));
        BadTerrainTileRegistry.initialize(gameDir);
        int x = 306 * 256 - EarthGenConfig.halfSpanForZoom(9);
        int z = 200 * 256 - EarthGenConfig.halfSpanForZoom(9);
        assertEquals(
                7,
                BadTerrainTileRegistry.coastlineSourceZoomFor(9, x + 128, z + 128).orElseThrow());
        assertTrue(BadTerrainTileRegistry.coastlineSourceZoomFor(9, x + 5, z + 128).isEmpty());
        assertEquals(
                8, BadTerrainTileRegistry.sourceZoomFor(9, new TileKey(306, 200)).orElseThrow());
        assertTrue(
                BadTerrainTileRegistry.coastlineSourceZoomFor(10, (x + 128) * 2, (z + 128) * 2)
                        .isEmpty());
        assertThrows(
                IllegalStateException.class,
                () ->
                        BadTerrainTileRegistry.parseMappingsGeoJson(
                                new StringReader(
                                        featureCollection(
                                                feature.replace(
                                                        "osm_coastline", "unrecognized")))));
    }

    @Test
    void resolverSettingsAreValidatedWithoutMixingFlatFields() {
        for (String resolver : new String[] {"bathymetry", "osm_coastline"}) {
            for (String invalid :
                    new String[] {
                        "null",
                        "[]",
                        "{}",
                        "{\"source_zoom\":7,\"min_target_zoom\":null}",
                        "{\"source_zoom\":6,\"wrong_field\":true}",
                        "{\"source_zoom\":\"6\"}",
                        "{\"source_zoom\":7.5}",
                        "{\"source_zoom\":5}",
                        "{\"source_zoom\":9,\"min_target_zoom\":8}",
                        "{\"source_zoom\":6,\"min_target_zoom\":11,\"max_target_zoom\":9}"
                    }) {
                String json = featureCollection(namedFeature(resolver, invalid));
                assertThrows(
                        IllegalStateException.class,
                        () -> BadTerrainTileRegistry.parseMappingsGeoJson(new StringReader(json)),
                        json);
            }
            String mixed =
                    featureCollection(
                            namedFeature(resolver, "{\"source_zoom\":7},\"source_zoom\":8"));
            assertThrows(
                    IllegalStateException.class,
                    () -> BadTerrainTileRegistry.parseMappingsGeoJson(new StringReader(mixed)));
        }
        String valid = featureCollection(namedFeature("bathymetry", "{\"source_zoom\":6}"));
        assertEquals(
                6,
                BadTerrainTileRegistry.parseMappingsGeoJson(new StringReader(valid))
                        .get(new BadTerrainTileRegistry.TargetTile(9, new TileKey(306, 200))));
    }

    private static String namedFeature(String resolver, String settings) {
        return polygonFeature(7, 9, 9, tilePolygonCoordinates(9, 306, 200))
                .replace(
                        propertiesJson(7, 9, 9),
                        "\"resolver\":\"" + resolver + "\",\"settings\":" + settings);
    }

    @Test
    void resolvedEntriesArePersistedAndLoadedFromDiskCache(@TempDir Path tempDir)
            throws IOException {
        Path gameDir = prepareGameDir(tempDir);
        BadTerrainTileRegistry.initialize(gameDir);
        BadTerrainTileRegistry.validateStartupRegistry();
        assertEquals(
                8, BadTerrainTileRegistry.sourceZoomFor(9, new TileKey(306, 200)).orElseThrow());

        BadTerrainTileRegistry.flushCacheForTesting();
        Path cacheFile = BadTerrainTileRegistry.cacheFilePathForTesting();
        assertNotNull(cacheFile);
        assertTrue(Files.isRegularFile(cacheFile));

        BadTerrainTileRegistry.resetForTesting();
        BadTerrainTileRegistry.initialize(gameDir);
        BadTerrainTileRegistry.validateStartupRegistry();
        assertEquals(1, BadTerrainTileRegistry.memoizedTargetTileCountForTesting());
        assertEquals(
                8, BadTerrainTileRegistry.sourceZoomFor(9, new TileKey(306, 200)).orElseThrow());
    }

    @Test
    void cacheKeyChangesWhenExternalGeoJsonChanges(@TempDir Path tempDir) throws IOException {
        Path gameDir = prepareGameDir(tempDir);
        BadTerrainTileRegistry.initialize(gameDir);
        BadTerrainTileRegistry.validateStartupRegistry();
        Path cacheFileWithoutExternal = BadTerrainTileRegistry.cacheFilePathForTesting();
        assertNotNull(cacheFileWithoutExternal);

        Path externalPath =
                gameDir.resolve("config").resolve(BadTerrainTileRegistry.EXTERNAL_CONFIG_FILE_NAME);
        Files.writeString(
                externalPath,
                featureCollection(polygonFeature(8, 9, 9, tilePolygonCoordinates(9, 320, 200))),
                StandardCharsets.UTF_8);

        BadTerrainTileRegistry.resetForTesting();
        BadTerrainTileRegistry.initialize(gameDir);
        BadTerrainTileRegistry.validateStartupRegistry();
        Path cacheFileWithExternal = BadTerrainTileRegistry.cacheFilePathForTesting();
        assertNotNull(cacheFileWithExternal);
        assertNotEquals(cacheFileWithoutExternal, cacheFileWithExternal);
    }

    @Test
    void corruptCacheFileFallsBackToLazyRecompute(@TempDir Path tempDir) throws IOException {
        Path gameDir = prepareGameDir(tempDir);
        BadTerrainTileRegistry.initialize(gameDir);
        BadTerrainTileRegistry.validateStartupRegistry();
        assertEquals(
                8, BadTerrainTileRegistry.sourceZoomFor(9, new TileKey(306, 200)).orElseThrow());
        BadTerrainTileRegistry.flushCacheForTesting();
        Path cacheFile = BadTerrainTileRegistry.cacheFilePathForTesting();
        assertNotNull(cacheFile);

        Files.writeString(cacheFile, "corrupted-cache", StandardCharsets.UTF_8);
        BadTerrainTileRegistry.resetForTesting();
        BadTerrainTileRegistry.initialize(gameDir);
        BadTerrainTileRegistry.validateStartupRegistry();
        assertEquals(
                8, BadTerrainTileRegistry.sourceZoomFor(9, new TileKey(306, 200)).orElseThrow());
    }

    private static Path prepareGameDir(Path tempDir) throws IOException {
        Path gameDir = tempDir.resolve("game");
        Files.createDirectories(gameDir.resolve("config"));
        return gameDir;
    }

    private static String featureCollection(String... features) {
        return """
        {
          "type": "FeatureCollection",
          "features": [%s]
        }
        """
                .formatted(String.join(",", features));
    }

    private static String polygonFeature(
            Integer sourceZoom,
            Integer minTargetZoom,
            Integer maxTargetZoom,
            String polygonCoordinates) {
        return """
        {
          "type": "Feature",
          "properties": {%s},
          "geometry": {
            "type": "Polygon",
            "coordinates": %s
          }
        }
        """
                .formatted(
                        propertiesJson(sourceZoom, minTargetZoom, maxTargetZoom),
                        polygonCoordinates);
    }

    private static String multiPolygonFeature(
            Integer sourceZoom,
            Integer minTargetZoom,
            Integer maxTargetZoom,
            String... polygonCoordinates) {
        return """
        {
          "type": "Feature",
          "properties": {%s},
          "geometry": {
            "type": "MultiPolygon",
            "coordinates": [%s]
          }
        }
        """
                .formatted(
                        propertiesJson(sourceZoom, minTargetZoom, maxTargetZoom),
                        String.join(",", polygonCoordinates));
    }

    private static String propertiesJson(
            Integer sourceZoom, Integer minTargetZoom, Integer maxTargetZoom) {
        StringBuilder builder = new StringBuilder();
        builder.append("\"source_zoom\": ").append(sourceZoom);
        if (minTargetZoom != null) {
            builder.append(", \"min_target_zoom\": ").append(minTargetZoom);
        }
        if (maxTargetZoom != null) {
            builder.append(", \"max_target_zoom\": ").append(maxTargetZoom);
        }
        return builder.toString();
    }

    private static String tilePolygonCoordinates(int zoom, int tileX, int tileY) {
        double west = tileLongitude(zoom, tileX);
        double east = tileLongitude(zoom, tileX + 1);
        double north = tileNorthLatitude(zoom, tileY);
        double south = tileNorthLatitude(zoom, tileY + 1);
        double insetLongitude = (east - west) * 0.2;
        double insetLatitude = (north - south) * 0.2;
        double insetWest = west + insetLongitude;
        double insetEast = east - insetLongitude;
        double insetNorth = north - insetLatitude;
        double insetSouth = south + insetLatitude;
        return """
        [[[%.15f, %.15f], [%.15f, %.15f], [%.15f, %.15f], [%.15f, %.15f], [%.15f, %.15f]]]
        """
                .formatted(
                        insetWest,
                        insetNorth,
                        insetEast,
                        insetNorth,
                        insetEast,
                        insetSouth,
                        insetWest,
                        insetSouth,
                        insetWest,
                        insetNorth);
    }

    private static double tileLongitude(int zoom, int tileX) {
        return tileX * (360.0 / Math.scalb(1.0, EarthGenConfig.validateZoom(zoom))) - 180.0;
    }

    private static double tileNorthLatitude(int zoom, int tileY) {
        double normalizedY = tileY / Math.scalb(1.0, EarthGenConfig.validateZoom(zoom));
        double mercatorN = Math.PI * (1.0 - (2.0 * normalizedY));
        return Math.toDegrees(Math.atan(Math.sinh(mercatorN)));
    }
}
