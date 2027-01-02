package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertDoesNotThrow;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.google.gson.JsonObject;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.nio.file.Files;
import java.nio.file.Path;

class PreviewRuntimeLeaseTest {
    @TempDir Path temporary;

    @Test
    void realProcessLockPreventsRuntimeMutationUntilReleaseAndAfterCrash() throws Exception {
        Path runtime = Files.createDirectory(temporary.resolve("runtime-data"));
        Path path = runtime.resolve("worker.lock");
        try (var child = PreviewTestLeaseProcess.start("runtime", runtime)) {
            assertThrows(
                    IllegalArgumentException.class, () -> PreviewRuntimeLease.acquire(runtime));
            child.close();
            try (var lease = PreviewRuntimeLease.acquire(runtime)) {
                lease.requireHeld(runtime);
            }
        }
        try (var child = PreviewTestLeaseProcess.start("runtime", runtime)) {
            assertThrows(
                    IllegalArgumentException.class, () -> PreviewRuntimeLease.acquire(runtime));
            child.crash();
            try (var lease = awaitReleasedLease(runtime)) {
                lease.requireHeld(runtime);
            }
        }
        assertTrue(
                Files.isRegularFile(path),
                "Persistent lock file must remain after normal exit and crash");
    }

    private static PreviewRuntimeLease awaitReleasedLease(Path runtime) throws Exception {
        long deadline = System.nanoTime() + java.util.concurrent.TimeUnit.SECONDS.toNanos(5);
        while (true) {
            try {
                return PreviewRuntimeLease.acquire(runtime);
            } catch (IllegalArgumentException busy) {
                if (System.nanoTime() >= deadline) {
                    throw busy;
                }
                Thread.sleep(10);
            }
        }
    }

    @Test
    void controllerNeedsHeldLeaseAndMatchingTokenWhilePidsAreOnlyDiagnostic() throws Exception {
        Path marker = temporary.resolve(".run.lock"), path = temporary.resolve(".controller.lock");
        JsonObject owner = new JsonObject();
        owner.addProperty("token", "fixture-token");
        owner.addProperty("processId", -1);
        Files.writeString(marker, owner.toString());
        JsonObject ownership = new JsonObject();
        ownership.addProperty("path", marker.toString());
        ownership.addProperty("lockPath", path.toString());
        ownership.addProperty("token", "fixture-token");
        JsonObject batch = new JsonObject();
        batch.add("ownership", ownership);
        try (var child = PreviewTestLeaseProcess.start("file", path)) {
            assertDoesNotThrow(() -> PreviewBatchWorker.verifyOwnership(batch));
            owner.addProperty("processId", ProcessHandle.current().pid());
            Files.writeString(marker, owner.toString());
            assertDoesNotThrow(() -> PreviewBatchWorker.verifyOwnership(batch));
            owner.addProperty("token", "replacement");
            Files.writeString(marker, owner.toString());
            assertThrows(
                    IllegalArgumentException.class,
                    () -> PreviewBatchWorker.verifyOwnership(batch));
            owner.addProperty("token", "fixture-token");
            Files.writeString(marker, owner.toString());
            child.close();
            assertThrows(
                    IllegalArgumentException.class,
                    () -> PreviewBatchWorker.verifyOwnership(batch));
        }
        ownership.remove("lockPath");
        assertTrue(
                assertThrows(
                                IllegalArgumentException.class,
                                () -> PreviewBatchWorker.verifyOwnership(batch))
                        .getMessage()
                        .contains("Legacy preview requests"));
    }

    @Test
    void closedOrWrongRuntimeLeaseCannotAuthorizeCacheWork() throws Exception {
        Path runtime = Files.createDirectory(temporary.resolve("runtime-data"));
        PreviewRuntimeLease lease = PreviewRuntimeLease.acquire(runtime);
        assertThrows(IllegalArgumentException.class, () -> lease.requireHeld(temporary));
        var cache = new PreviewSourceCache(lease, 1);
        lease.close();
        assertThrows(IllegalArgumentException.class, () -> new PreviewSourceCache(lease, 1));
        assertThrows(IllegalArgumentException.class, () -> cache.completedTask(new JsonObject()));
        try (var replacement = PreviewRuntimeLease.acquire(runtime)) {
            lease.close();
            assertThrows(
                    IllegalArgumentException.class, () -> PreviewRuntimeLease.acquire(runtime));
            replacement.requireHeld(runtime);
        }
    }
}
