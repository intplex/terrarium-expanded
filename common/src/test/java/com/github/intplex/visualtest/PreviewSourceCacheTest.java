package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Assumptions;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;

class PreviewSourceCacheTest {
    @TempDir Path temporary;
    private final java.util.Map<Path, PreviewRuntimeLease> leases = new java.util.LinkedHashMap<>();

    @AfterEach
    void releaseRuntimeLeases() throws Exception {
        for (var lease : leases.values()) {
            lease.close();
        }
    }

    private PreviewSourceCache cache(Path runtime, long maximumBytes) throws IOException {
        PreviewRuntimeLease lease = leases.get(runtime);
        if (lease == null) {
            lease = PreviewRuntimeLease.acquire(runtime);
            leases.put(runtime, lease);
        }
        return new PreviewSourceCache(lease, maximumBytes);
    }

    @Test
    void knownSourcesUseTheirConsumedByteLengthsAndRetainTheBudget() throws Exception {
        Path runtime = Files.createDirectory(temporary.resolve("runtime-data"));
        var cache = cache(runtime, 6);
        Path first = tile(runtime, "0", 3);
        cache.completedTask(observations(observed("terrarium", "0/0", 3)));
        cache.completedTask(observations(observed("terrarium", "0/0", 3)));
        assertEquals(3, cache.statistics().get("retainedBytes").getAsLong());
        Path second = tile(runtime, "1", 4);
        cache.completedTask(observations(observed("terrarium", "0/1", 4)));
        assertFalse(Files.exists(first));
        assertTrue(Files.exists(second));
        Files.write(second, new byte[5]);
        cache.completedTask(observations(observed("terrarium", "0/1", 5)));
        assertEquals(5, cache.statistics().get("retainedBytes").getAsLong());
        assertEquals(1, cache.statistics().get("retainedFiles").getAsInt());
    }

    @Test
    void evictionRechecksKnownEntriesAndPreservesJunctionTargets() throws Exception {
        Assumptions.assumeTrue(System.getProperty("os.name").startsWith("Windows"));
        Path runtime = Files.createDirectory(temporary.resolve("runtime-data"));
        var cache = cache(runtime, 12);
        Path original = tile(runtime, "0", 8);
        cache.completedTask(observations(observed("terrarium", "0/0", 8)));
        Path link = original.getParent();
        Files.delete(original);
        Files.delete(link);
        Path foreign = Files.createDirectory(temporary.resolve("foreign"));
        Path target = Files.writeString(foreign.resolve("0.png"), "player data");
        Process process =
                new ProcessBuilder(
                                "cmd",
                                "/d",
                                "/c",
                                "mklink",
                                "/J",
                                link.toString(),
                                foreign.toString())
                        .redirectErrorStream(true)
                        .redirectOutput(ProcessBuilder.Redirect.DISCARD)
                        .start();
        Assumptions.assumeTrue(process.waitFor() == 0, "Directory junction creation unavailable");
        try {
            Path water = runtime.resolve("cache/terrarium_expanded/surface_water/8/0/0.png");
            Files.createDirectories(water.getParent());
            Files.write(water, new byte[8]);
            assertThrows(
                    IllegalArgumentException.class,
                    () ->
                            cache.completedTask(
                                    observations(
                                            observed("terrarium", "0/0", 8),
                                            observed("surface-water", "0/0", 8))));
            assertEquals("player data", Files.readString(target));
        } finally {
            Files.delete(link);
        }
    }

    @Test
    void completedTaskPrunesLeastRecentlyDemandedBytesAndPreservesEvidence() throws Exception {
        Path runtime = Files.createDirectory(temporary.resolve("runtime-data"));
        var cache = cache(runtime, 6);
        Path first = tile(runtime, "0", 3), second = tile(runtime, "1", 3);
        cache.completedTask(inventory("0", "1"));
        Path config =
                Files.createDirectories(runtime.resolve("config")).resolve("source.properties");
        Files.writeString(config, "retained source configuration");
        Path evidence =
                Files.writeString(temporary.resolve("numeric-plane.bin"), "immutable plane");
        Path foreign = first.resolveSibling("notes.txt");
        Files.writeString(foreign, "foreign text");
        Path third = tile(runtime, "2", 3);
        JsonObject consumed = inventory("0", "2");
        String originalInventory = consumed.toString();
        JsonObject result = cache.completedTask(consumed);
        assertTrue(Files.exists(first));
        assertFalse(Files.exists(second));
        assertTrue(Files.exists(third));
        assertEquals(6, result.get("retainedBytes").getAsInt());
        assertEquals(1, result.get("evictedFiles").getAsInt());
        assertEquals(3, result.get("evictedBytes").getAsInt());
        assertEquals(originalInventory, consumed.toString());
        assertEquals("retained source configuration", Files.readString(config));
        assertEquals("immutable plane", Files.readString(evidence));
        assertEquals("foreign text", Files.readString(foreign));
    }

    @Test
    void budgetMaintenanceDoesNotRunWhileTheProducerIsWriting() throws Exception {
        Path runtime = Files.createDirectory(temporary.resolve("runtime-data"));
        var cache = cache(runtime, 1);
        Path completed = tile(runtime, "0", 8);
        Path partial = completed.resolveSibling("1.png.part");
        Files.write(partial, new byte[8]);
        assertTrue(Files.exists(completed));
        assertTrue(Files.exists(partial));
        assertEquals(0, cache.statistics().get("evictedFiles").getAsInt());
        cache.completedTask(inventory("0"));
        assertFalse(Files.exists(completed));
        // Only demanded completed files enter the task-boundary LRU. Closed-worker cleanup owns
        // leftovers.
        assertTrue(Files.exists(partial));
    }

    @Test
    void missingFilesAndReplacedMissingMarkersDoNotBreakEvictionAccounting() throws Exception {
        Path runtime = Files.createDirectory(temporary.resolve("runtime-data"));
        var cache = cache(runtime, 4);
        Path marker = runtime.resolve("cache/terrarium_expanded/terrarium/8/0/0.png.missing");
        Files.createDirectories(marker.getParent());
        Files.write(marker, new byte[3]);
        cache.completedTask(inventory("0"));
        Files.delete(marker);
        Path second = tile(runtime, "1", 3), third = tile(runtime, "2", 3);
        JsonObject result = cache.completedTask(inventory("1", "2"));
        assertFalse(Files.exists(second));
        assertTrue(Files.exists(third));
        assertEquals(3, result.get("retainedBytes").getAsInt());
        assertEquals(3, result.get("evictedBytes").getAsInt());
        assertEquals(1, result.get("evictedFiles").getAsInt());
    }

    @Test
    void completedTaskBoundsDemandedMissingMarkersAndInterruptedWrites() throws Exception {
        Path runtime = Files.createDirectory(temporary.resolve("runtime-data"));
        var cache = cache(runtime, 1);
        Path directory =
                Files.createDirectories(runtime.resolve("cache/terrarium_expanded/terrarium/8/0"));
        Path missing = Files.write(directory.resolve("0.png.missing"), new byte[2]);
        Path partial = Files.write(directory.resolve("0.png.part"), new byte[2]);
        JsonObject result = cache.completedTask(inventory("0"));
        assertFalse(Files.exists(missing));
        assertFalse(Files.exists(partial));
        assertEquals(0, result.get("retainedBytes").getAsInt());
        assertEquals(4, result.get("evictedBytes").getAsInt());
        assertEquals(2, result.get("evictedFiles").getAsInt());
    }

    @Test
    void reopeningOwnedCacheCanApplyANewBudgetWithoutChangingConfiguration() throws Exception {
        Path runtime = Files.createDirectory(temporary.resolve("runtime-data"));
        var cache = cache(runtime, 8);
        tile(runtime, "0", 3);
        tile(runtime, "1", 3);
        cache.completedTask(inventory("0", "1"));
        JsonObject marker =
                JsonParser.parseString(Files.readString(runtime.resolve(PreviewSourceCache.MARKER)))
                        .getAsJsonObject();
        assertEquals(ProcessHandle.current().pid(), marker.get("processId").getAsLong());
        assertEquals(
                runtime.resolve("cache").toString(), marker.get("cacheDirectory").getAsString());
        var reopened = cache(runtime, 3);
        assertEquals(3, reopened.statistics().get("retainedBytes").getAsInt());
    }

    @Test
    void unmarkedExistingCacheAndChangedOwnershipAreNeverPruned() throws Exception {
        Path runtime = Files.createDirectory(temporary.resolve("runtime-data"));
        Path original = tile(runtime, "0", 8);
        assertThrows(IllegalArgumentException.class, () -> cache(runtime, 1));
        assertEquals(8, Files.size(original));
        assertFalse(Files.exists(runtime.resolve(PreviewSourceCache.MARKER)));
        Path own = Files.createDirectories(temporary.resolve("owned/runtime-data"));
        var cache = cache(own, 1);
        Path payload = tile(own, "0", 8);
        JsonObject marker =
                JsonParser.parseString(Files.readString(own.resolve(PreviewSourceCache.MARKER)))
                        .getAsJsonObject();
        marker.addProperty("cacheDirectory", temporary.resolve("player-cache").toString());
        Files.writeString(own.resolve(PreviewSourceCache.MARKER), marker.toString());
        assertThrows(IllegalArgumentException.class, () -> cache.completedTask(inventory("0")));
        assertEquals(8, Files.size(payload));
    }

    @Test
    void redirectedSourceFilesCannotDeleteTheirTargets() throws Exception {
        Path runtime = Files.createDirectory(temporary.resolve("runtime-data"));
        var cache = cache(runtime, 1);
        Path target = Files.writeString(temporary.resolve("player-data.png"), "player bytes");
        Path link = runtime.resolve("cache/terrarium_expanded/terrarium/8/0/0.png");
        Files.createDirectories(link.getParent());
        try {
            Files.createSymbolicLink(link, target);
        } catch (IOException | UnsupportedOperationException denied) {
            Assumptions.assumeTrue(false, "Symbolic links unavailable");
        }
        assertThrows(IllegalArgumentException.class, () -> cache.completedTask(inventory("0")));
        assertEquals("player bytes", Files.readString(target));
    }

    @Test
    void reusedOrForeignPidMetadataDoesNotBlockAnActuallyOwnedRuntime() throws Exception {
        Path runtime = Files.createDirectory(temporary.resolve("runtime-data"));
        cache(runtime, 8);
        Path payload = tile(runtime, "0", 8);
        Path markerPath = runtime.resolve(PreviewSourceCache.MARKER);
        JsonObject marker = JsonParser.parseString(Files.readString(markerPath)).getAsJsonObject();
        marker.addProperty("processId", ProcessHandle.current().parent().orElseThrow().pid());
        Files.writeString(markerPath, marker.toString());
        var reopened = cache(runtime, 1);
        assertEquals(0, reopened.statistics().get("retainedBytes").getAsLong());
        assertFalse(Files.exists(payload));
        assertEquals(
                ProcessHandle.current().pid(),
                JsonParser.parseString(Files.readString(markerPath))
                        .getAsJsonObject()
                        .get("processId")
                        .getAsLong());
    }

    private static JsonObject observed(String dataset, String resource, int bytes) {
        JsonObject record = new JsonObject();
        record.addProperty("dataset", dataset);
        record.addProperty("resource", resource);
        record.addProperty("zoom", 8);
        JsonObject version = new JsonObject();
        version.addProperty("sha256", "a".repeat(64));
        version.addProperty("bytes", bytes);
        JsonArray versions = new JsonArray();
        versions.add(version);
        record.add("versions", versions);
        JsonArray outcomes = new JsonArray();
        outcomes.add("decoded");
        record.add("outcomes", outcomes);
        return record;
    }

    private static JsonObject observations(JsonObject... values) {
        JsonArray records = new JsonArray();
        for (JsonObject value : values) {
            records.add(value);
        }
        JsonObject result = new JsonObject();
        result.add("records", records);
        return result;
    }

    private static Path tile(Path runtime, String y, int bytes) throws IOException {
        Path path = runtime.resolve("cache/terrarium_expanded/terrarium/8/0/" + y + ".png");
        Files.createDirectories(path.getParent());
        Files.write(path, new byte[bytes]);
        return path;
    }

    private static JsonObject inventory(String... ys) {
        JsonArray records = new JsonArray();
        for (String y : ys) {
            JsonObject record = new JsonObject();
            record.addProperty("dataset", "terrarium");
            record.addProperty("zoom", 8);
            record.addProperty("resource", "0/" + y);
            records.add(record);
        }
        JsonObject result = new JsonObject();
        result.add("records", records);
        return result;
    }
}
