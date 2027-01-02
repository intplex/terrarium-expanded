package com.github.intplex.earth.terrain;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.github.intplex.earth.EarthGenConfig;
import com.github.intplex.earth.terrain.RemotePngTileStore.HttpStatusException;
import com.github.intplex.earth.terrain.RemotePngTileStore.MissingTileException;
import com.google.gson.JsonArray;
import com.google.gson.JsonObject;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.io.IOException;
import java.net.URI;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicInteger;

class SourceInputInventoryTest {
    @TempDir Path temporary;
    private static final TileKey KEY = new TileKey(1, 2);

    private record Value(int estimatedBytes) implements WeightedCacheValue {}

    @Test
    void concurrentRepeatedObservationsKeepExactCountsAllVersionsAndIoTotals() throws Exception {
        ExecutorService executor = Executors.newFixedThreadPool(8);
        try (SourceInputInventory scope = SourceInputInventory.start("parallel-fixture")) {
            var source =
                    SourceInputObservation.descriptor("terrarium", "https://example.org/tiles", 8);
            var pending = new java.util.ArrayList<java.util.concurrent.Future<?>>();
            for (int worker = 0; worker < 8; worker++) {
                final int index = worker;
                pending.add(
                        executor.submit(() -> {
                            for (int n = 0; n < 1000; n++) {
                                scope.observe(
                                        source,
                                        "1/2",
                                        "version-" + index % 2,
                                        index % 2 + 1,
                                        "decoded",
                                        index % 2 == 0 ? "memory" : "network");
                                scope.io("download", 1_000_000, 2, index % 2 == 0);
                            }
                        }));
            }
            for (var future : pending) {
                future.get();
            }
            JsonObject input = record(scope);
            assertEquals(8000, input.get("observations").getAsLong());
            assertEquals(2, input.getAsJsonArray("versions").size());
            assertEquals("[\"memory\",\"network\"]", input.get("origins").toString());
            JsonObject io =
                    scope.toJson()
                            .getAsJsonObject("ioTimings")
                            .getAsJsonObject("operations")
                            .getAsJsonObject("download");
            assertEquals(8000, io.get("calls").getAsLong());
            assertEquals(4000, io.get("failures").getAsLong());
            assertEquals(8.0, io.get("totalSeconds").getAsDouble());
            assertEquals(16000, io.get("bytes").getAsLong());
        } finally {
            executor.shutdownNow();
        }
    }

    private RemotePngTileStore<Value> store(
            ExecutorService executor, RemotePngTileStore.TileFetcher fetcher) {
        return new RemotePngTileStore<>(
                new RemotePngTileStore.StoreConfig<>(
                        temporary,
                        executor,
                        fetcher,
                        (bytes, key) -> new Value(bytes.length),
                        key -> true,
                        1024,
                        120,
                        0),
                SourceInputObservation.descriptor(
                        "terrarium", "https://EXAMPLE.org:443/tiles/", 10));
    }

    private static JsonObject record(SourceInputInventory scope) {
        JsonArray records = scope.toJson().getAsJsonArray("records");
        assertEquals(1, records.size());
        return records.get(0).getAsJsonObject();
    }

    @Test
    void coldDiskAndMemoryReadsIdentifyExactDecoderBytes() {
        ExecutorService executor = Executors.newSingleThreadExecutor();
        AtomicInteger downloads = new AtomicInteger();
        byte[] bytes = {1, 2, 3};
        try (SourceInputInventory scope = SourceInputInventory.start("preview-generation")) {
            RemotePngTileStore<Value> tiles =
                    store(
                            executor,
                            key -> {
                                downloads.incrementAndGet();
                                return bytes;
                            });
            try {
                tiles.requireTile(KEY);
                tiles.requireTile(KEY);
                tiles.clearMemoryCache();
                tiles.requireTile(KEY);
                JsonObject input = record(scope);
                assertEquals("https://example.org/tiles", input.get("provider").getAsString());
                assertEquals("1/2", input.get("resource").getAsString());
                assertEquals(3, input.get("observations").getAsInt());
                assertEquals("[\"disk\",\"memory\",\"network\"]", input.get("origins").toString());
                assertEquals(
                        SourceInputObservation.sha256(bytes),
                        input.getAsJsonArray("versions")
                                .get(0)
                                .getAsJsonObject()
                                .get("sha256")
                                .getAsString());
                assertTrue(scope.toJson().get("stableBatchIdentity").getAsBoolean());
                assertEquals(1, downloads.get());
            } finally {
                tiles.close();
            }
        } finally {
            executor.shutdownNow();
        }
    }

    @Test
    void replayCacheHitsUseSeparateInventoryWithoutDownloadingAgain() {
        ExecutorService executor = Executors.newSingleThreadExecutor();
        AtomicInteger downloads = new AtomicInteger();
        RemotePngTileStore<Value> tiles;
        JsonObject original;
        try {
            try (SourceInputInventory generation =
                    SourceInputInventory.start("preview-generation")) {
                tiles =
                        store(
                                executor,
                                key -> {
                                    downloads.incrementAndGet();
                                    return new byte[] {7};
                                });
                tiles.requireTile(KEY);
                original = generation.toJson();
            }
            try (SourceInputInventory replay = SourceInputInventory.start("preview-replay")) {
                tiles.requireTile(KEY);
                assertEquals("[\"memory\"]", record(replay).get("origins").toString());
                assertEquals(
                        original.getAsJsonArray("records").get(0).getAsJsonObject().get("versions"),
                        record(replay).get("versions"));
                assertEquals(1, downloads.get());
            } finally {
                tiles.close();
            }
            assertEquals(
                    1,
                    original.getAsJsonArray("records")
                            .get(0)
                            .getAsJsonObject()
                            .get("observations")
                            .getAsInt());
        } finally {
            executor.shutdownNow();
        }
    }

    @Test
    void changedBytesAtSameUrlRemainTwoVersions() throws IOException {
        ExecutorService executor = Executors.newSingleThreadExecutor();
        try (SourceInputInventory scope = SourceInputInventory.start("preview-generation")) {
            RemotePngTileStore<Value> tiles = store(executor, key -> new byte[] {1});
            try {
                tiles.requireTile(KEY);
                tiles.clearMemoryCache();
                Files.write(temporary.resolve("1/2.png"), new byte[] {2, 3});
                tiles.requireTile(KEY);
                assertEquals(2, record(scope).getAsJsonArray("versions").size());
                assertTrue(record(scope).get("changedBytes").getAsBoolean());
                assertFalse(scope.toJson().get("stableBatchIdentity").getAsBoolean());
                assertEquals(1, scope.toJson().get("changedKeys").getAsInt());
            } finally {
                tiles.close();
            }
        } finally {
            executor.shutdownNow();
        }
    }

    @Test
    void facadeKnownMissingCacheRetainsReplayOutcomeWithoutAdditionalDownload() {
        AtomicInteger downloads = new AtomicInteger();
        try {
            try (SourceInputInventory generation =
                    SourceInputInventory.start("preview-generation")) {
                var terrain =
                        TerrariumTileService.forTesting(
                                new TerrariumTileService.Config(
                                        temporary.resolve("terrain"),
                                        Executors.newSingleThreadExecutor(),
                                        key -> {
                                            throw new AssertionError(
                                                    "Water probe must not read terrain");
                                        },
                                        8,
                                        0,
                                        EarthGenConfig.activeZoom()));
                var water =
                        SurfaceWaterTileService.forTesting(
                                new SurfaceWaterTileService.Config(
                                        temporary.resolve("water"),
                                        Executors.newSingleThreadExecutor(),
                                        key -> {
                                            downloads.incrementAndGet();
                                            throw new HttpStatusException(
                                                    404, URI.create("https://example.org/missing"));
                                        },
                                        8,
                                        0,
                                        EarthGenConfig.activeWaterZoom()));
                TerrainServices.overrideServicesForTesting(terrain, null, null, water);
                var probe =
                        EarthSamplingFacade.sampleSurfaceWater(
                                0, 0, EarthSamplingFacade.chunkLocalCaches());
                assertEquals(EarthSamplingResult.SurfaceWaterStatus.MISSING, probe.status());
            }
            try (SourceInputInventory replay = SourceInputInventory.start("preview-replay")) {
                var probe =
                        EarthSamplingFacade.sampleSurfaceWater(
                                0, 0, EarthSamplingFacade.chunkLocalCaches());
                assertEquals(EarthSamplingResult.SurfaceWaterStatus.MISSING, probe.status());
                JsonObject input = record(replay);
                assertEquals("surface-water", input.get("dataset").getAsString());
                assertEquals("[\"missing\"]", input.get("outcomes").toString());
                assertEquals("[\"known-missing-memory\"]", input.get("origins").toString());
                assertEquals(0, input.getAsJsonArray("versions").size());
                assertFalse(replay.toJson().get("stableBatchIdentity").getAsBoolean());
                assertEquals(1, downloads.get());
            }
        } finally {
            TerrainServices.resetForTesting();
        }
    }

    @Test
    void rejectedCachedDecoderBytesAreRetainedBeforeReplacement() throws IOException {
        ExecutorService executor = Executors.newSingleThreadExecutor();
        Files.createDirectories(temporary.resolve("1"));
        Files.write(temporary.resolve("1/2.png"), new byte[] {0});
        try (SourceInputInventory scope = SourceInputInventory.start("preview-generation")) {
            RemotePngTileStore<Value> tiles =
                    new RemotePngTileStore<>(
                            new RemotePngTileStore.StoreConfig<>(
                                    temporary,
                                    executor,
                                    key -> new byte[] {1},
                                    (bytes, key) -> {
                                        if (bytes[0] == 0) {
                                            throw new IllegalStateException("invalid fixture");
                                        }
                                        return new Value(bytes.length);
                                    },
                                    key -> true,
                                    1024,
                                    120,
                                    0),
                            SourceInputObservation.descriptor(
                                    "terrarium", "https://example.org/tiles", 10));
            try {
                tiles.requireTile(KEY);
                assertEquals(2, record(scope).getAsJsonArray("versions").size());
                assertEquals(
                        "[\"decode-failed\",\"decoded\"]",
                        record(scope).get("outcomes").toString());
                assertFalse(scope.toJson().get("stableBatchIdentity").getAsBoolean());
            } finally {
                tiles.close();
            }
        } finally {
            executor.shutdownNow();
        }
    }

    @Test
    void missingMarkerAndFailedRequiredReadStayMissing() {
        ExecutorService executor = Executors.newSingleThreadExecutor();
        AtomicInteger downloads = new AtomicInteger();
        try (SourceInputInventory scope = SourceInputInventory.start("preview-generation")) {
            RemotePngTileStore<Value> tiles =
                    store(
                            executor,
                            key -> {
                                downloads.incrementAndGet();
                                throw new HttpStatusException(
                                        404, URI.create("https://example.org/tiles/10/1/2.png"));
                            });
            try {
                assertThrows(MissingTileException.class, () -> tiles.requireTile(KEY));
                assertThrows(MissingTileException.class, () -> tiles.requireTile(KEY));
                assertEquals(1, downloads.get());
                assertEquals("[\"missing\"]", record(scope).get("outcomes").toString());
                assertEquals(0, record(scope).getAsJsonArray("versions").size());
                assertEquals(1, scope.toJson().get("missingKeys").getAsInt());
                assertFalse(scope.toJson().get("stableBatchIdentity").getAsBoolean());
            } finally {
                tiles.close();
            }
        } finally {
            executor.shutdownNow();
        }
    }

    @Test
    void temporaryFailureDoesNotInventBytes() {
        ExecutorService executor = Executors.newSingleThreadExecutor();
        try (SourceInputInventory scope = SourceInputInventory.start("preview-generation")) {
            RemotePngTileStore<Value> tiles =
                    store(
                            executor,
                            key -> {
                                throw new IOException("offline");
                            });
            try {
                assertThrows(TileUnavailableException.class, () -> tiles.requireTile(KEY));
                assertEquals("[\"unavailable\"]", record(scope).get("outcomes").toString());
                assertEquals(0, record(scope).getAsJsonArray("versions").size());
            } finally {
                tiles.close();
            }
        } finally {
            executor.shutdownNow();
        }
    }

    @Test
    void classpathResourcesRetainHashAndUnknownCacheIsExplicit() {
        String hash;
        try (SourceInputInventory generation = SourceInputInventory.start("preview-generation")) {
            hash = SourceInputObservation.resource("mapping", "/mapping.csv", new byte[] {0, 5});
            assertTrue(generation.toJson().get("stableBatchIdentity").getAsBoolean());
        }
        try (SourceInputInventory replay = SourceInputInventory.start("preview-replay")) {
            SourceInputObservation.resourceIdentity("mapping", "/mapping.csv", hash, 2);
            assertEquals(
                    hash,
                    record(replay)
                            .getAsJsonArray("versions")
                            .get(0)
                            .getAsJsonObject()
                            .get("sha256")
                            .getAsString());
            SourceInputObservation.resourceIdentity("mapping", "/mapping.csv", null, -1);
            assertFalse(replay.toJson().get("stableBatchIdentity").getAsBoolean());
        }
    }

    @Test
    void disabledInventoryDoesNotHashOrRetainResourceBytes() {
        assertFalse(SourceInputObservation.enabled());
        assertNull(SourceInputObservation.resource("mapping", "/mapping.csv", new byte[] {1}));
        assertNull(SourceInputObservation.descriptor("terrain", "https://example.org", 10));
    }

    @Test
    void providerNormalizationStripsCredentialsAndUnsafeUris() {
        assertEquals(
                "https://example.org/tiles",
                SourceInputInventory.normalizeProvider(
                        "https://user:password@EXAMPLE.ORG:443/tiles/?token=secret#fragment"));
        assertEquals(
                "http://example.org",
                SourceInputInventory.normalizeProvider("http://EXAMPLE.ORG:80/"));
        assertEquals(
                "unavailable", SourceInputInventory.normalizeProvider("file:///private/token"));
        assertEquals("unavailable", SourceInputInventory.normalizeProvider("bad endpoint"));
    }

    @Test
    void scopesCannotOverlapAndClosedReportsRemainReadable() {
        SourceInputInventory scope = SourceInputInventory.start("preview-generation");
        try {
            assertThrows(
                    IllegalStateException.class,
                    () -> SourceInputInventory.start("preview-replay"));
        } finally {
            scope.close();
        }
        assertFalse(SourceInputObservation.enabled());
        assertEquals("preview-generation", scope.toJson().get("phase").getAsString());
    }
}
