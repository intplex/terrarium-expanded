package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assumptions.assumeTrue;

import com.google.gson.JsonObject;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.util.Arrays;
import java.util.zip.GZIPOutputStream;

class WorldgenLogEvidenceTest {
    @TempDir Path run;
    private static final String SUMMARY =
            "[23:59:42] [Server thread/INFO] [TX-WORLDGEN] Active Earth generator: zoom=8 seed=7123456";

    @Test
    void collectsCurrentLogAndPreservesExactObservedBytes() throws Exception {
        Path latest = log("latest.log", "startup\n" + SUMMARY + "\n");
        byte[] before = Files.readAllBytes(latest);
        JsonObject result = WorldgenLogEvidence.collect(run);
        assertEquals("complete", result.get("status").getAsString());
        assertEquals(SUMMARY, result.getAsJsonArray("summaries").get(0).getAsString());
        JsonObject source = result.getAsJsonArray("sources").get(0).getAsJsonObject();
        assertEquals("runtime/logs/latest.log", source.get("sourcePath").getAsString());
        assertEquals("plain-utf8", source.get("encoding").getAsString());
        Path snapshot = run.resolve(source.get("retainedPath").getAsString());
        assertArrayEquals(before, Files.readAllBytes(snapshot));
        assertEquals(FoundationFiles.sha256(snapshot), source.get("observedSha256").getAsString());
        Files.writeString(latest, "later shutdown messages\n", StandardOpenOption.APPEND);
        assertArrayEquals(
                before,
                Files.readAllBytes(snapshot),
                "Source may advance but the observed snapshot stays immutable");
    }

    @Test
    void findsPreMidnightSummaryInGzipRolloverWhenLatestContainsOnlyShutdown() throws Exception {
        log("latest.log", "[00:01:23] All chunks are saved\n");
        Path rolled = gzip("2026-12-12-1.log.gz", SUMMARY + "\n");
        byte[] before = Files.readAllBytes(rolled);
        JsonObject result = WorldgenLogEvidence.collect(run);
        assertEquals(1, result.getAsJsonArray("summaries").size());
        assertEquals(SUMMARY, result.getAsJsonArray("summaries").get(0).getAsString());
        JsonObject source = result.getAsJsonArray("sources").get(0).getAsJsonObject();
        assertEquals("gzip", source.get("encoding").getAsString());
        assertEquals("runtime/logs/2026-12-12-1.log.gz", source.get("sourcePath").getAsString());
        assertArrayEquals(
                before, Files.readAllBytes(run.resolve(source.get("retainedPath").getAsString())));
        assertArrayEquals(
                before, Files.readAllBytes(rolled), "Original rolled bytes must not change");
    }

    @Test
    void readsPlainRolloverAndIgnoresUnrelatedDebugOrCachedFiles() throws Exception {
        log("2026-12-12-1.log", SUMMARY + "\n");
        log("latest.log", "shutdown\n");
        log("debug.log", SUMMARY + " not a selected source\n");
        log("foreign.log", SUMMARY + " not a Minecraft rollover\n");
        JsonObject result = WorldgenLogEvidence.collect(run);
        assertEquals(2, result.get("scannedFiles").getAsInt());
        assertEquals(1, result.getAsJsonArray("summaries").size());
    }

    @Test
    void absentSummaryRemainsMissingAndNoSnapshotDirectoryIsCreated() throws Exception {
        log("latest.log", "ordinary startup and shutdown\n");
        JsonObject result = WorldgenLogEvidence.collect(run);
        assertEquals("missing", result.get("status").getAsString());
        assertEquals(
                2,
                result.get("collectionAttempts").getAsInt(),
                "Missing evidence gets one bounded re-enumeration, not an unbounded wait");
        assertTrue(result.getAsJsonArray("summaries").isEmpty());
        assertFalse(Files.exists(run.resolve("logs/worldgen-summary")));
    }

    @Test
    void reenumeratesWhenLatestRollsAfterTheDirectoryWasListed() throws Exception {
        Path latest = log("latest.log", SUMMARY + "\n");
        JsonObject result =
                WorldgenLogEvidence.collect(
                        run,
                        (path, attempt) -> {
                            if (attempt == 0
                                    && path.getFileName().toString().equals("latest.log")) {
                                Files.move(latest, latest.resolveSibling("2026-12-12-1.log"));
                                Files.writeString(latest, "[00:00:01] new-day shutdown\n");
                            }
                        });
        assertEquals("complete", result.get("status").getAsString());
        assertEquals(2, result.get("collectionAttempts").getAsInt());
        assertEquals(SUMMARY, result.getAsJsonArray("summaries").get(0).getAsString());
        assertTrue(Files.exists(run.resolve("logs/worldgen-summary/2026-12-12-1.log")));
        assertFalse(Files.exists(run.resolve("logs/worldgen-summary/latest.log")));
    }

    @Test
    void retriesADisappearedLatestAndFindsItsNewRolledName() throws Exception {
        Path latest = log("latest.log", SUMMARY + "\n");
        JsonObject result =
                WorldgenLogEvidence.collect(
                        run,
                        (path, attempt) -> {
                            if (attempt == 0) {
                                Files.move(latest, latest.resolveSibling("2026-12-12-1.log"));
                            }
                        });
        assertEquals("complete", result.get("status").getAsString());
        assertEquals(2, result.get("collectionAttempts").getAsInt());
        assertEquals("NoSuchFileException", result.get("retryReason").getAsString());
    }

    @Test
    void retriesTruncatedCompressionBeforePublishingAnyPartialScan() throws Exception {
        log("2026-12-12-1.log", SUMMARY + "\n");
        Path compressed = gzip("2026-12-12-2.log.gz", "later shutdown\n");
        byte[] complete = Files.readAllBytes(compressed);
        Files.write(compressed, Arrays.copyOf(complete, 8));
        JsonObject result =
                WorldgenLogEvidence.collect(
                        run,
                        (path, attempt) -> {
                            if (attempt == 1 && path.equals(compressed)) {
                                assertFalse(
                                        Files.exists(run.resolve("logs/worldgen-summary")),
                                        "A partial scan must not publish immutable snapshots before retry");
                                Files.write(compressed, complete);
                            }
                        });
        assertEquals("complete", result.get("status").getAsString());
        assertEquals(2, result.get("collectionAttempts").getAsInt());
        assertEquals(1, result.getAsJsonArray("sources").size());
        assertEquals(SUMMARY, result.getAsJsonArray("summaries").get(0).getAsString());
        assertTrue(Files.exists(run.resolve("logs/worldgen-summary/2026-12-12-1.log")));
    }

    @Test
    void malformedAndExpandedGzipAreRejectedInsteadOfInventingASummary() throws Exception {
        Path file = log("2026-12-12-1.log.gz", "not gzip");
        assertThrows(IOException.class, () -> WorldgenLogEvidence.collect(run));
        Files.delete(file);
        try (var output = new GZIPOutputStream(Files.newOutputStream(file))) {
            byte[] repeated = new byte[8192];
            for (int n = 0; n <= WorldgenLogEvidence.MAX_FILE_BYTES / repeated.length; n++) {
                output.write(repeated);
            }
        }
        assertTrue(Files.size(file) < WorldgenLogEvidence.MAX_FILE_BYTES);
        assertThrows(IOException.class, () -> WorldgenLogEvidence.collect(run));
        assertFalse(Files.exists(run.resolve("logs/worldgen-summary")));
    }

    @Test
    void oversizePlainFileAndTooManyRolloverFilesAreBounded() throws Exception {
        Path huge = log("latest.log", "");
        try (var channel = Files.newByteChannel(huge, StandardOpenOption.WRITE)) {
            channel.position(WorldgenLogEvidence.MAX_FILE_BYTES);
            channel.write(ByteBuffer.wrap(new byte[] {0}));
        }
        assertThrows(IOException.class, () -> WorldgenLogEvidence.collect(run));
        Files.delete(huge);
        for (int n = 0; n <= WorldgenLogEvidence.MAX_FILES; n++) {
            log("2026-12-12-" + n + ".log", "");
        }
        assertThrows(IOException.class, () -> WorldgenLogEvidence.collect(run));
    }

    @Test
    void cannotOverwriteAnEarlierLogObservation() throws Exception {
        log("latest.log", SUMMARY + "\n");
        WorldgenLogEvidence.collect(run);
        Path snapshot = run.resolve("logs/worldgen-summary/latest.log");
        byte[] before = Files.readAllBytes(snapshot);
        assertThrows(IOException.class, () -> WorldgenLogEvidence.collect(run));
        assertArrayEquals(before, Files.readAllBytes(snapshot));
    }

    @Test
    void linkedLogOutsideRuntimeIsRejected() throws Exception {
        Path outside = run.resolve("outside.log");
        Files.writeString(outside, SUMMARY);
        Path logs = Files.createDirectories(run.resolve("runtime/logs"));
        boolean supported;
        try {
            Files.createSymbolicLink(logs.resolve("latest.log"), outside);
            supported = true;
        } catch (IOException | UnsupportedOperationException failure) {
            supported = false;
        }
        assumeTrue(supported, "Creating links is unavailable in this test environment");
        assertThrows(IOException.class, () -> WorldgenLogEvidence.collect(run));
        assertFalse(Files.exists(run.resolve("logs/worldgen-summary")));
    }

    private Path log(String name, String content) throws IOException {
        Path path = run.resolve("runtime/logs").resolve(name);
        Files.createDirectories(path.getParent());
        Files.writeString(path, content, StandardCharsets.UTF_8);
        return path;
    }

    private Path gzip(String name, String content) throws IOException {
        Path path = log(name, "");
        try (var output = new GZIPOutputStream(Files.newOutputStream(path))) {
            output.write(content.getBytes(StandardCharsets.UTF_8));
        }
        return path;
    }
}
