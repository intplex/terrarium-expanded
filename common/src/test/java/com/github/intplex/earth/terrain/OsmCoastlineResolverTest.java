package com.github.intplex.earth.terrain;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assertions.fail;

import com.github.intplex.earth.EarthGenConfig;
import com.google.gson.JsonObject;
import com.mojang.serialization.JsonOps;
import com.sun.net.httpserver.HttpServer;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.DisabledIfEnvironmentVariable;
import org.junit.jupiter.api.io.TempDir;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.DataOutputStream;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Arrays;
import java.util.List;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.CyclicBarrier;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.stream.IntStream;
import java.util.zip.GZIPOutputStream;

class OsmCoastlineResolverTest {
    private static final LandElevationBoundary.PrimarySampler UNKNOWN_PRIMARY = (x, z) -> null;
    @TempDir Path tempDir;
    private final ExecutorService executor = Executors.newSingleThreadExecutor();
    private final List<String> requests = new CopyOnWriteArrayList<>();
    private HttpServer server;
    private String root;
    private OsmCoastlineResolver resolver;

    @BeforeEach
    void setUp() throws IOException {
        server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext(
                "/",
                exchange -> {
                    String path = exchange.getRequestURI().getPath();
                    requests.add(path);
                    String resource =
                            path.replaceFirst("^/(osm-coastlines/v1|mirror)/", "/coastline/");
                    try (exchange;
                            var stream = getClass().getResourceAsStream(resource)) {
                        byte[] bytes =
                                stream == null
                                        ? arcticMaskFixture(resource)
                                        : stream.readAllBytes();
                        if (bytes == null) {
                            exchange.sendResponseHeaders(404, -1);
                        } else {
                            exchange.sendResponseHeaders(200, bytes.length);
                            exchange.getResponseBody().write(bytes);
                        }
                    }
                });
        server.start();
        root = "http://127.0.0.1:" + server.getAddress().getPort() + "/osm-coastlines/v1";
        resolver = new OsmCoastlineResolver(tempDir, root + "/", executor, 8L << 20, 0);
    }

    private static byte[] arcticMaskFixture(String resource) throws IOException {
        TileKey region =
                switch (resource) {
                    case "/coastline/6/19/3.bin.gz" -> new TileKey(19, 3);
                    case "/coastline/6/19/7.bin.gz" -> new TileKey(19, 7);
                    case "/coastline/6/20/5.bin.gz" -> new TileKey(20, 5);
                    case "/coastline/6/29/11.bin.gz" -> new TileKey(29, 11);
                    default -> null;
                };
        if (region == null) {
            return null;
        }
        // Synthetic masks exercise the reported ocean coordinates without provider downloads.
        // One recorded Greenland shore column is land; geographic comparisons stay in local
        // evidence.
        byte[] flags = new byte[256 * 256];
        if (region.equals(new TileKey(29, 11))) {
            Arrays.fill(flags, (byte) 1);
        }
        byte[] landPatch = new byte[64 * 64 / 8];
        if (region.equals(new TileKey(20, 5))) {
            int x = ((-11610 + 32768) * 16) & 16383;
            int z = ((-26656 + 32768) * 16) & 16383;
            flags[z / 64 * 256 + x / 64] = 2;
            int bit = z % 64 * 64 + x % 64;
            landPatch[bit / 8] = (byte) (0x80 >> (bit % 8));
        }
        var bytes = new ByteArrayOutputStream();
        try (var output = new DataOutputStream(new GZIPOutputStream(bytes))) {
            output.writeInt(0x54584331); // TXC1
            output.writeByte(region.x());
            output.writeByte(region.y());
            output.write(flags);
            if (region.equals(new TileKey(20, 5))) {
                output.write(landPatch);
            }
        }
        return bytes.toByteArray();
    }

    @AfterEach
    void close() {
        TerrainServices.resetForTesting();
        if (resolver != null) {
            resolver.close();
        }
        if (server != null) {
            server.stop(0);
        }
        executor.shutdownNow();
    }

    @Test
    @DisabledIfEnvironmentVariable(named = "TERRARIUM_COASTLINE_BASE_URL", matches = ".*")
    void switchingWorldSourcesDownloadsOnlyRequestedRegionsAndUsesSeparateDiskCaches() {
        TerrainServices.bootstrap(tempDir);
        var first = profile(root);
        var second = profile(root.replace("/osm-coastlines/v1", "/mirror"));
        TerrainServices.syncEarthProfile(first);
        assertTrue(requests.isEmpty());
        assertTrue(
                TerrainServices.requireContext().services().coastline().isOcean(-12330, -26924, 8));
        TerrainServices.syncEarthZoom(12);
        assertTrue(
                TerrainServices.requireContext()
                        .services()
                        .coastline()
                        .isOcean(-12330 * 16, -26924 * 16, 12));
        assertEquals(List.of("/osm-coastlines/v1/6/19/5.bin.gz"), requests);

        TerrainServices.syncEarthProfile(first);
        TerrainServices.syncEarthProfile(second);
        var switched = TerrainServices.requireContext().services().coastline();
        assertTrue(switched.isOcean(-12330, -26924, 8));
        assertTrue(switched.isOcean(-16210, -27102, 8));
        TerrainServices.syncEarthProfile(first);
        assertTrue(
                TerrainServices.requireContext().services().coastline().isOcean(-12330, -26924, 8));
        assertEquals(
                List.of(
                        "/osm-coastlines/v1/6/19/5.bin.gz",
                        "/mirror/6/19/5.bin.gz",
                        "/mirror/6/16/5.bin.gz"),
                requests);
    }

    private static EarthGenerationProfile profile(String url) {
        JsonObject source = new JsonObject();
        source.addProperty("coastline_base_url", url);
        return EarthGenerationProfile.CODEC.codec().parse(JsonOps.INSTANCE, source).getOrThrow();
    }

    @Test
    void downloadsOnlyOnDemandReusesDiskAcrossZoomsAndRepairsCorruptCache() throws IOException {
        assertTrue(requests.isEmpty());
        assertTrue(resolver.isOcean(-12330, -26924, 8));
        assertTrue(resolver.isOcean(-12330 * 16, -26924 * 16, 12));
        assertEquals(1, requests.size());
        Path file = OsmCoastlineResolver.cacheRoot(tempDir, root).resolve("19/5.bin.gz");
        assertTrue(Files.isRegularFile(file));
        resolver.clear();
        assertTrue(resolver.isOcean(-12330, -26924, 8));
        assertEquals(1, requests.size());
        Files.write(file, new byte[] {1, 2, 3});
        resolver.clear();
        assertTrue(resolver.isOcean(-12330, -26924, 8));
        assertEquals(2, requests.size());
        assertTrue(Files.size(file) > 3);
        assertNotEquals(
                file.getParent().getParent(),
                OsmCoastlineResolver.cacheRoot(tempDir, root + "-new"));
    }

    @Test
    void concurrentColdSamplesOnlyDownloadTheRequestedRegionOnce() throws Exception {
        assertTrue(requests.isEmpty());
        int count = 16;
        var start = new CyclicBarrier(count);
        try (var workers = Executors.newFixedThreadPool(count)) {
            var samples =
                    IntStream.range(0, count)
                            .mapToObj(i ->
                                    workers.submit(() -> {
                                        start.await(10, TimeUnit.SECONDS);
                                        return resolver.isOcean(-12330, -26924, 8);
                                    }))
                            .toList();
            for (var sample : samples) {
                assertTrue(sample.get(10, TimeUnit.SECONDS));
            }
        }
        assertEquals(List.of("/osm-coastlines/v1/6/19/5.bin.gz"), requests);
    }

    @Test
    void aMissingMaskCanBePublishedAndRetriedWithoutRestart() {
        assertThrows(TileUnavailableException.class, () -> resolver.isOcean(0, 0, 8));
        assertThrows(TileUnavailableException.class, () -> resolver.isOcean(0, 0, 8));
        assertEquals(2, requests.size());
        assertEquals(0L, resolver.weightBytes());
    }

    @Test
    void shorelineSamplesStayAlignedWithIntegerBlockCoordinatesAcrossWorldZooms() {
        // At these two shoreline crossings a half-pixel shift at z12 flips the first sample.
        for (int zoom = 8; zoom <= 12; zoom++) {
            int scale = 1 << (zoom - 8);
            assertTrue(resolver.isOcean(-12332 * scale, -26895 * scale, zoom));
            assertFalse(resolver.isOcean(-12331 * scale, -26895 * scale, zoom));
            assertFalse(resolver.isOcean(-16226 * scale, -27123 * scale, zoom));
            assertTrue(resolver.isOcean(-16225 * scale, -27123 * scale, zoom));
        }
    }

    @Test
    void positiveCornersDoNotCancelAdjacentDepth() {
        var pin = EarthGenConfig.geoToBlock(81.49, -89.044, 8).orElseThrow();
        // This column falls halfway between source x=43 and x=44 in tile 6/16/5.
        var sample =
                resolver.resolve(
                        pin.x(),
                        pin.z(),
                        8,
                        6,
                        12.0,
                        (source, key, x, y) -> {
                            assertEquals(new TileKey(16, 5), key);
                            return x == 43 ? -200.0 : 1000.0;
                        },
                        UNKNOWN_PRIMARY,
                        null);
        assertTrue(sample.ocean());
        assertEquals(-100.0, sample.meters());
    }

    @Test
    void depthZoomChangesIndependentlyOfMaskGrid() {
        var pin = EarthGenConfig.geoToBlock(81.344258, -67.729529, 8).orElseThrow();
        var sample =
                resolver.resolve(
                        pin.x(),
                        pin.z(),
                        8,
                        7,
                        0.03125,
                        (source, key, x, y) -> {
                            assertEquals(new TileKey(39, 11), key);
                            return -120.0;
                        },
                        UNKNOWN_PRIMARY,
                        null);
        assertTrue(sample.ocean());
        assertEquals(-120.0, sample.meters());
    }

    @Test
    void keepsUsefulPrimaryBedAndDistinguishesMissingDepthFromValidZeros() {
        var pin = EarthGenConfig.geoToBlock(81.344258, -67.729529, 8).orElseThrow();
        var deep =
                resolver.resolve(
                        pin.x(),
                        pin.z(),
                        8,
                        6,
                        -200.0,
                        (source, key, x, y) -> fail("A submerged primary bed does not need repair"),
                        UNKNOWN_PRIMARY,
                        null);
        assertTrue(deep.ocean());
        assertEquals(-200.0, deep.meters());
        assertThrows(
                TileUnavailableException.class,
                () ->
                        resolver.resolve(
                                pin.x(),
                                pin.z(),
                                8,
                                6,
                                0.0,
                                (source, key, x, y) -> null,
                                UNKNOWN_PRIMARY,
                                null));
        var shallow =
                resolver.resolve(
                        pin.x(),
                        pin.z(),
                        8,
                        6,
                        -0.25,
                        (source, key, x, y) -> 0.0,
                        UNKNOWN_PRIMARY,
                        null);
        assertEquals(-0.25, shallow.meters());
        assertEquals(
                EarthGenConfig.DEFAULT_SEA_LEVEL - 2,
                shallow.terrainY(EarthGenerationProfile.defaults()));
    }

    @Test
    void shallowChannelTraceReportsActualOsmDecisionEvenWhenEffectiveMetresStayZero() {
        var pin = EarthGenConfig.geoToBlock(81.344258, -67.729529, 8).orElseThrow();
        var trace =
                new TerrainSampleProvenance.Builder(
                        pin.x(), pin.z(), 8, TerrainSampleProvenance.PREVIEW_PHASE);
        var observed =
                resolver.resolve(
                        pin.x(),
                        pin.z(),
                        8,
                        6,
                        0.0,
                        (source, key, x, y) -> 0.0,
                        UNKNOWN_PRIMARY,
                        trace);
        var ordinary =
                resolver.resolve(
                        pin.x(),
                        pin.z(),
                        8,
                        6,
                        0.0,
                        (source, key, x, y) -> 0.0,
                        UNKNOWN_PRIMARY,
                        null);
        assertEquals(ordinary, observed);
        assertEquals("osm-shallow", trace.configured.reason());
        assertEquals(0.0, trace.configured.resultMeters());
        assertTrue(observed.ocean());
        assertEquals(
                EarthGenConfig.DEFAULT_SEA_LEVEL - 2,
                observed.terrainY(EarthGenerationProfile.defaults()));
    }

    @Test
    void checksMaskIdentityAndIntegrityAndNeverCachesAbsentRegions() throws IOException {
        assertThrows(TileUnavailableException.class, () -> resolver.isOcean(0, 0, 8));
        assertEquals(0L, resolver.weightBytes());
        byte[] bytes;
        try (var stream = getClass().getResourceAsStream("/coastline/6/19/5.bin.gz")) {
            assertNotNull(stream);
            bytes = stream.readAllBytes();
        }
        assertThrows(
                IOException.class,
                () ->
                        OsmCoastlineResolver.decode(
                                new ByteArrayInputStream(bytes), new TileKey(16, 5)));
        byte[] truncated = Arrays.copyOf(bytes, bytes.length - 2);
        assertThrows(
                IOException.class,
                () ->
                        OsmCoastlineResolver.decode(
                                new ByteArrayInputStream(truncated), new TileKey(19, 5)));
        bytes[bytes.length - 8] ^= 1;
        assertThrows(
                IOException.class,
                () ->
                        OsmCoastlineResolver.decode(
                                new ByteArrayInputStream(bytes), new TileKey(19, 5)));
    }

    @Test
    void anUnusableLandHeightDoesNotTurnAnIslandIntoOcean() {
        var point = EarthGenConfig.geoToBlock(81.4, -67.73, 12).orElseThrow();
        var land =
                resolver.resolve(
                        point.x(),
                        point.z(),
                        12,
                        6,
                        -350.0,
                        (source, key, x, y) -> fail("No depth sample on land"),
                        UNKNOWN_PRIMARY,
                        null);
        assertFalse(land.ocean());
        assertEquals(0.0, land.meters());
        assertEquals(
                EarthGenConfig.DEFAULT_SEA_LEVEL - 1,
                land.terrainY(EarthGenerationProfile.defaults()));
    }

    @Test
    void landBoundarySearchDoesNotDemandMasksOutsideTheRegisteredRegionalMirror() {
        BadTerrainTileRegistry.initialize(tempDir);
        var edge = EarthGenConfig.geoToBlock(75, -11.25, 8).orElseThrow();
        int x = edge.x() - 1, z = edge.z();
        assertTrue(BadTerrainTileRegistry.coastlineSourceZoomFor(8, x, z).isPresent());
        assertTrue(BadTerrainTileRegistry.coastlineSourceZoomFor(8, x + 1, z).isEmpty());
        var land =
                resolver.resolve(
                        x,
                        z,
                        8,
                        6,
                        0,
                        (source, key, px, py) -> 1000.0,
                        (qx, qz) -> {
                            assertTrue(
                                    qx < edge.x(),
                                    "Do not inspect an unsupported primary anchor beyond the active polygon");
                            return 0.0;
                        },
                        null);
        assertFalse(land.ocean());
        assertEquals(1000.0, land.meters());
        assertEquals(
                List.of("/osm-coastlines/v1/6/29/11.bin.gz"),
                requests,
                "The neighboring 6/30/11 mask is outside the regional mirror and must never be fetched");
    }

    @Test
    void newlyCoveredOffshoreZeroPlateausUseDepthAndHaveAnEligibleWaterBandAtEveryZoom() {
        BadTerrainTileRegistry.initialize(tempDir);
        int[][] points = {{-13308, -29503, -106}, {-11787, -26759, -460}, {-12459, -25504, -282}};
        for (int zoom = 8; zoom <= 12; zoom++) {
            int scale = 1 << (zoom - 8);
            for (int[] point : points) {
                int x = point[0] * scale, z = point[1] * scale;
                int sourceZoom =
                        BadTerrainTileRegistry.coastlineSourceZoomFor(zoom, x, z).orElseThrow();
                var resolved =
                        resolver.resolve(
                                x,
                                z,
                                zoom,
                                sourceZoom,
                                0.0,
                                (source, key, px, py) -> (double) point[2],
                                UNKNOWN_PRIMARY,
                                null);
                assertTrue(resolved.ocean());
                assertEquals(point[2], resolved.meters());
                int bed = resolved.terrainY(EarthGenerationProfile.defaults());
                assertTrue(
                        bed < EarthGenConfig.DEFAULT_SEA_LEVEL - 1,
                        "Accepted ocean must contain a real water band rather than exposed sea-level ground");
                assertEquals(
                        EarthGenConfig.DEFAULT_SEA_LEVEL - 1,
                        MappedWaterPolicy.mappedWaterSurfaceY(
                                bed, EarthGenConfig.DEFAULT_SEA_LEVEL, true, false, 0));
            }
        }
        assertEquals(
                3,
                requests.size(),
                "World scale changes must reuse the same three geographic mask regions");
    }

    @Test
    void expandedCoverageKeepsRecordedLandAndSeaColumnsSeparate() {
        BadTerrainTileRegistry.initialize(tempDir);
        // The Greenland pair uses the synthetic mask's explicit land column.
        int[][] shores = {{-12332, -12331, -26895}, {-11611, -11610, -26656}};
        for (int zoom = 8; zoom <= 12; zoom++) {
            int scale = 1 << (zoom - 8);
            for (int[] shore : shores) {
                int seaX = shore[0] * scale, landX = shore[1] * scale, z = shore[2] * scale;
                assertTrue(
                        BadTerrainTileRegistry.coastlineSourceZoomFor(zoom, seaX, z).isPresent());
                assertTrue(
                        BadTerrainTileRegistry.coastlineSourceZoomFor(zoom, landX, z).isPresent());
                var sea =
                        resolver.resolve(
                                seaX,
                                z,
                                zoom,
                                6,
                                0.0,
                                (source, key, px, py) -> -100.0,
                                UNKNOWN_PRIMARY,
                                null);
                var land =
                        resolver.resolve(
                                landX,
                                z,
                                zoom,
                                6,
                                200.0,
                                (source, key, px, py) ->
                                        fail(
                                                "A real coastal land column must retain its primary elevation"),
                                UNKNOWN_PRIMARY,
                                null);
                assertTrue(sea.ocean());
                assertTrue(
                        sea.terrainY(EarthGenerationProfile.defaults())
                                < EarthGenConfig.DEFAULT_SEA_LEVEL - 1);
                assertFalse(land.ocean());
                assertEquals(200.0, land.meters());
            }
        }
    }
}
