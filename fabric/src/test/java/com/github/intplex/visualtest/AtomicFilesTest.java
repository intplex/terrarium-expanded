package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assumptions.assumeTrue;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.io.IOException;
import java.nio.file.AtomicMoveNotSupportedException;
import java.nio.file.Files;
import java.nio.file.OpenOption;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.nio.file.StandardOpenOption;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.TimeUnit;

class AtomicFilesTest {
    @TempDir Path temporary;

    @Test
    void actualWindowsReaderWithoutDeleteSharingCannotBreakRootManifestPublication()
            throws Exception {
        assumeTrue(
                System.getProperty("os.name").startsWith("Windows"), "Windows sharing semantics");
        Path manifest = temporary.resolve("manifest.json");
        FoundationFiles.writeRecord(manifest, record("incomplete"));
        long before = AtomicFiles.retryCount();
        CompletableFuture<Void> publication;
        OpenOption noDeleteSharing =
                (OpenOption)
                        Class.forName("com.sun.nio.file.ExtendedOpenOption")
                                .getField("NOSHARE_DELETE")
                                .get(null);
        try (var reader =
                Files.newByteChannel(manifest, StandardOpenOption.READ, noDeleteSharing)) {
            publication =
                    CompletableFuture.runAsync(() -> {
                        try {
                            FoundationFiles.writeRecord(manifest, record("passed"));
                        } catch (IOException failure) {
                            throw new java.util.concurrent.CompletionException(failure);
                        }
                    });
            long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(1);
            while (AtomicFiles.retryCount() == before
                    && !publication.isDone()
                    && System.nanoTime() < deadline) {
                Thread.sleep(5);
            }
            assertTrue(
                    AtomicFiles.retryCount() > before,
                    "The actual reader must exercise the shared retry path");
            assertEquals(
                    "incomplete",
                    read(manifest).get("status").getAsString(),
                    "Old complete manifest stays visible while replacement is denied");
        }
        publication.get(3, TimeUnit.SECONDS);
        assertEquals("passed", read(manifest).get("status").getAsString());
        noPartialFiles();
    }

    @Test
    void sharingReasonRetriesAndUnsupportedAtomicFilesystemNeverFallsBackToPartialReplacement()
            throws Exception {
        Path destination = temporary.resolve("results.json");
        FoundationFiles.writeRecord(destination, record("incomplete"));
        int[] attempts = {0};
        long before = AtomicFiles.retryCount();
        AtomicFiles.writeRecord(
                destination,
                record("passed"),
                (source, target) -> {
                    if (++attempts[0] == 1) {
                        throw new java.nio.file.FileSystemException(
                                source.toString(),
                                target.toString(),
                                "The file is being used by another process");
                    }
                    Files.move(
                            source,
                            target,
                            StandardCopyOption.ATOMIC_MOVE,
                            StandardCopyOption.REPLACE_EXISTING);
                },
                500);
        assertEquals(2, attempts[0]);
        assertTrue(AtomicFiles.retryCount() > before);
        attempts[0] = 0;
        assertThrows(
                AtomicMoveNotSupportedException.class,
                () ->
                        AtomicFiles.writeRecord(
                                destination,
                                record("failed"),
                                (source, target) -> {
                                    attempts[0]++;
                                    throw new AtomicMoveNotSupportedException(
                                            source.toString(),
                                            target.toString(),
                                            "Atomic rename unavailable");
                                },
                                500));
        assertEquals(1, attempts[0]);
        assertEquals("passed", read(destination).get("status").getAsString());
        noPartialFiles();
    }

    private static JsonObject record(String status) {
        JsonObject result = new JsonObject();
        result.addProperty("status", status);
        return result;
    }

    private static JsonObject read(Path path) throws IOException {
        return JsonParser.parseString(Files.readString(path)).getAsJsonObject();
    }

    private void noPartialFiles() throws IOException {
        try (var entries = Files.list(temporary)) {
            assertTrue(entries.noneMatch(p -> p.toString().endsWith(".partial")));
        }
    }
}
