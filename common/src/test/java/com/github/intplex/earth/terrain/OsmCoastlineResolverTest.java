package com.github.intplex.earth.terrain;

import com.github.intplex.earth.EarthGenConfig;
import com.google.gson.JsonObject;
import com.mojang.serialization.JsonOps;
import com.sun.net.httpserver.HttpServer;
import java.io.ByteArrayInputStream;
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
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.DisabledIfEnvironmentVariable;
import org.junit.jupiter.api.io.TempDir;

import static org.junit.jupiter.api.Assertions.*;

class OsmCoastlineResolverTest {
    @TempDir Path tempDir;
    private final ExecutorService executor = Executors.newSingleThreadExecutor();
    private final List<String> requests = new CopyOnWriteArrayList<>();
    private HttpServer server;
    private String root;
    private OsmCoastlineResolver resolver;

    @BeforeEach
    void setUp() throws IOException {
        server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/", exchange -> {
            String path = exchange.getRequestURI().getPath();
            requests.add(path);
            try (exchange; var stream = getClass().getResourceAsStream(path.replaceFirst("^/(osm-coastlines/v1|mirror)/", "/coastline/"))) {
                if (stream == null) {
                    exchange.sendResponseHeaders(404, -1);
                } else {
                    byte[] bytes = stream.readAllBytes();
                    exchange.sendResponseHeaders(200, bytes.length);
                    exchange.getResponseBody().write(bytes);
                }
            }
        });
        server.start();
        root = "http://127.0.0.1:" + server.getAddress().getPort() + "/osm-coastlines/v1";
        resolver = new OsmCoastlineResolver(tempDir, root + "/", executor, 8L << 20, 0);
    }

    @AfterEach
    void close() {
        TerrainServices.resetForTesting();
        if (resolver != null) resolver.close();
        if (server != null) server.stop(0);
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
        assertTrue(TerrainServices.requireContext().services().coastline().isOcean(-12330, -26924, 8));
        TerrainServices.syncEarthZoom(12);
        assertTrue(TerrainServices.requireContext().services().coastline().isOcean(-12330 * 16, -26924 * 16, 12));
        assertEquals(List.of("/osm-coastlines/v1/6/19/5.bin.gz"), requests);

        TerrainServices.syncEarthProfile(first);
        TerrainServices.syncEarthProfile(second);
        var switched = TerrainServices.requireContext().services().coastline();
        assertTrue(switched.isOcean(-12330, -26924, 8));
        assertTrue(switched.isOcean(-16210, -27102, 8));
        TerrainServices.syncEarthProfile(first);
        assertTrue(TerrainServices.requireContext().services().coastline().isOcean(-12330, -26924, 8));
        assertEquals(List.of("/osm-coastlines/v1/6/19/5.bin.gz", "/mirror/6/19/5.bin.gz", "/mirror/6/16/5.bin.gz"), requests);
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
        Files.write(file, new byte[]{1, 2, 3});
        resolver.clear();
        assertTrue(resolver.isOcean(-12330, -26924, 8));
        assertEquals(2, requests.size());
        assertTrue(Files.size(file) > 3);
        assertNotEquals(file.getParent().getParent(), OsmCoastlineResolver.cacheRoot(tempDir, root + "-new"));
    }

    @Test
    void concurrentColdSamplesOnlyDownloadTheRequestedRegionOnce() throws Exception {
        assertTrue(requests.isEmpty());
        int count = 16;
        var start = new CyclicBarrier(count);
        try (var workers = Executors.newFixedThreadPool(count)) {
            var samples = IntStream.range(0, count).mapToObj(i -> workers.submit(() -> {
                start.await(10, TimeUnit.SECONDS);
                return resolver.isOcean(-12330, -26924, 8);
            })).toList();
            for (var sample : samples) assertTrue(sample.get(10, TimeUnit.SECONDS));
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
        var sample = resolver.resolve(pin.x(), pin.z(), 8, 6, 12.0, (key, x, y) -> {
            assertEquals(new TileKey(16, 5), key);
            return x == 43 ? -200.0 : 1000.0;
        }, null);
        assertTrue(sample.ocean());
        assertEquals(-100.0, sample.meters());
    }

    @Test
    void depthZoomChangesIndependentlyOfMaskGrid() {
        var pin = EarthGenConfig.geoToBlock(81.344258, -67.729529, 8).orElseThrow();
        var sample = resolver.resolve(pin.x(), pin.z(), 8, 7, 0.03125, (key, x, y) -> {
            assertEquals(new TileKey(39, 11), key);
            return -120.0;
        }, null);
        assertTrue(sample.ocean());
        assertEquals(-120.0, sample.meters());
    }

    @Test
    void keepsUsefulPrimaryBedAndDistinguishesMissingDepthFromValidZeros() {
        var pin = EarthGenConfig.geoToBlock(81.344258, -67.729529, 8).orElseThrow();
        var deep = resolver.resolve(pin.x(), pin.z(), 8, 6, -200.0,
            (key, x, y) -> fail("A submerged primary bed does not need repair"), null);
        assertTrue(deep.ocean());
        assertEquals(-200.0, deep.meters());
        assertThrows(TileUnavailableException.class, () ->
            resolver.resolve(pin.x(), pin.z(), 8, 6, 0.0, (key, x, y) -> null, null));
        var shallow = resolver.resolve(pin.x(), pin.z(), 8, 6, -0.25, (key, x, y) -> 0.0, null);
        assertEquals(-0.25, shallow.meters());
        assertEquals(EarthGenConfig.DEFAULT_SEA_LEVEL - 2, shallow.terrainY(EarthGenerationProfile.defaults()));
    }

    @Test
    void shallowChannelTraceReportsActualOsmDecisionEvenWhenEffectiveMetresStayZero() {
        var pin = EarthGenConfig.geoToBlock(81.344258, -67.729529, 8).orElseThrow();
        var trace = new TerrainSampleProvenance.Builder(pin.x(), pin.z(), 8, TerrainSampleProvenance.PREVIEW_PHASE);
        var observed = resolver.resolve(pin.x(), pin.z(), 8, 6, 0.0, (key, x, y) -> 0.0, trace);
        var ordinary = resolver.resolve(pin.x(), pin.z(), 8, 6, 0.0, (key, x, y) -> 0.0, null);
        assertEquals(ordinary, observed);
        assertEquals("osm-shallow", trace.configured.reason());
        assertEquals(0.0, trace.configured.resultMeters());
        assertTrue(observed.ocean());
        assertEquals(EarthGenConfig.DEFAULT_SEA_LEVEL - 2, observed.terrainY(EarthGenerationProfile.defaults()));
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
        assertThrows(IOException.class, () ->
            OsmCoastlineResolver.decode(new ByteArrayInputStream(bytes), new TileKey(16, 5)));
        byte[] truncated = Arrays.copyOf(bytes, bytes.length - 2);
        assertThrows(IOException.class, () ->
            OsmCoastlineResolver.decode(new ByteArrayInputStream(truncated), new TileKey(19, 5)));
        bytes[bytes.length - 8] ^= 1;
        assertThrows(IOException.class, () ->
            OsmCoastlineResolver.decode(new ByteArrayInputStream(bytes), new TileKey(19, 5)));
    }

    @Test
    void anUnusableLandHeightDoesNotTurnAnIslandIntoOcean() {
        var point = EarthGenConfig.geoToBlock(81.4, -67.73, 12).orElseThrow();
        var land = resolver.resolve(point.x(), point.z(), 12, 6, -350.0,
            (key, x, y) -> fail("No depth sample on land"), null);
        assertFalse(land.ocean());
        assertEquals(0.0, land.meters());
        assertEquals(EarthGenConfig.DEFAULT_SEA_LEVEL - 1, land.terrainY(EarthGenerationProfile.defaults()));
    }
}
