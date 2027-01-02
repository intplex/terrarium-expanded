package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.nio.ByteBuffer;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;

class SourceArchiveTest {
    @TempDir Path run;

    @Test
    void preservesTileBytesAndSanitizesCredentialBearingMissingMarkers() throws Exception {
        JsonObject data = snapshot();
        add(data, "terrarium/8/1/2.png", "tile-bytes", "first-observed-after-run");
        add(
                data,
                "surface_water/8/1/2.png.missing",
                "status=404\nuri=https://user:secret@example.test/private?token=super-private-token-123\n",
                "changed-during-run");
        data.addProperty("sources", "https://user:secret@example.test");
        JsonObject result = SourceArchive.archive(run, data);
        assertEquals("complete", result.get("status").getAsString());
        assertFalse(result.get("exactConsumptionKnown").getAsBoolean());
        assertEquals(
                "tile-bytes",
                Files.readString(run.resolve("data/source-archive/terrarium/8/1/2.png")));
        assertEquals(
                "status=404\nuri=redacted\n",
                Files.readString(
                        run.resolve("data/source-archive/surface_water/8/1/2.png.missing")));
        String receipt = Files.readString(run.resolve("data/source-archive/archive.json"));
        assertFalse(receipt.contains("secret"));
        assertFalse(receipt.contains("super-private-token-123"));
        assertFalse(receipt.contains("example.test"));
        JsonObject marker = result.getAsJsonArray("files").get(0).getAsJsonObject();
        assertFalse(marker.get("byteIdenticalToCache").getAsBoolean());
        assertNotEquals(marker.get("sha256"), marker.get("sourceSha256"));
    }

    @Test
    void samplesRestoredTilesAndRejectsTraversalOrPostSnapshotChanges() throws Exception {
        JsonObject data = snapshot();
        for (int x = 0; x < 20; x++) {
            add(
                    data,
                    "ecoregions/8/" + x + "/2.png",
                    "restored-" + x,
                    "unchanged-from-restored-cache");
        }
        add(data, "ecoregions/8/100/2.png", "fresh", "first-observed-after-run");
        add(data, "ecoregions/8/101/2.png", "before", "changed-during-run");
        Files.writeString(
                run.resolve("runtime/cache/terrarium_expanded/ecoregions/8/101/2.png"), "after");
        JsonObject unsafe = new JsonObject();
        unsafe.addProperty("path", "../../private-token.png");
        unsafe.addProperty("sha256", "0".repeat(64));
        data.getAsJsonArray("after").add(unsafe);
        JsonObject result = SourceArchive.archive(run, data);
        assertEquals("partial", result.get("status").getAsString());
        assertEquals(17, result.get("retainedFiles").getAsInt());
        assertEquals(5, result.get("skippedFiles").getAsInt());
        assertTrue(Files.isRegularFile(run.resolve("data/source-archive/ecoregions/8/100/2.png")));
        assertFalse(Files.exists(run.resolve("data/source-archive/ecoregions/8/101/2.png")));
        assertFalse(result.toString().contains("private-token"));
        assertEquals(
                "unavailable",
                SourceArchive.archive(run, data).get("status").getAsString(),
                "Existing archives must be preserved");
    }

    @Test
    void oversizeCandidateDoesNotExhaustBudgetOrPreventSmallerEvidence() throws Exception {
        JsonObject data = snapshot();
        Path huge = run.resolve("runtime/cache/terrarium_expanded/terrarium/8/0/0.png");
        Files.createDirectories(huge.getParent());
        try (var channel =
                Files.newByteChannel(
                        huge, StandardOpenOption.CREATE_NEW, StandardOpenOption.WRITE)) {
            channel.position(SourceArchive.MAX_BYTES);
            channel.write(ByteBuffer.wrap(new byte[] {0}));
        }
        JsonObject candidate = new JsonObject();
        candidate.addProperty("path", "terrarium/8/0/0.png");
        candidate.addProperty("sha256", "0".repeat(64));
        candidate.addProperty("originObservation", "first-observed-after-run");
        data.getAsJsonArray("after").add(candidate);
        add(data, "terrarium/8/1/1.png", "small", "first-observed-after-run");
        JsonObject result = SourceArchive.archive(run, data);
        assertEquals(1, result.get("retainedFiles").getAsInt());
        assertTrue(Files.isRegularFile(run.resolve("data/source-archive/terrarium/8/1/1.png")));
        try (var paths = Files.walk(run.resolve("data/source-archive"))) {
            long size =
                    paths.filter(Files::isRegularFile)
                            .mapToLong(path -> {
                                try {
                                    return Files.size(path);
                                } catch (Exception e) {
                                    throw new AssertionError(e);
                                }
                            })
                            .sum();
            assertTrue(size <= SourceArchive.MAX_BYTES);
        }
    }

    private JsonObject snapshot() {
        JsonObject data = new JsonObject();
        data.add("after", new JsonArray());
        return data;
    }

    private void add(JsonObject data, String path, String content, String origin) throws Exception {
        Path file = run.resolve("runtime/cache/terrarium_expanded").resolve(path);
        Files.createDirectories(file.getParent());
        Files.writeString(file, content);
        JsonObject item = new JsonObject();
        item.addProperty("path", path);
        item.addProperty("sha256", FoundationFiles.sha256(file));
        item.addProperty("originObservation", origin);
        data.getAsJsonArray("after").add(item);
    }
}
