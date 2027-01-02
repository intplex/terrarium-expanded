package com.github.intplex.visualtest;

import com.google.gson.GsonBuilder;
import com.google.gson.JsonObject;

import java.io.IOException;
import java.io.InterruptedIOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.AccessDeniedException;
import java.nio.file.FileSystemException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.nio.file.StandardOpenOption;
import java.util.Locale;
import java.util.UUID;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicLong;

/** Shared atomic evidence publication. Call on an IO worker when a GameTest context is active. */
final class AtomicFiles {
    private static final AtomicLong RETRIES = new AtomicLong();

    private AtomicFiles() {}

    @FunctionalInterface
    interface Mover {
        void move(Path source, Path destination) throws IOException;
    }

    static long retryCount() {
        return RETRIES.get();
    }

    static void writeRecord(Path destination, JsonObject record) throws IOException {
        writeRecord(destination, record, AtomicFiles::moveOnce, 2000);
    }

    static void writeRecord(Path destination, JsonObject record, Mover mover, long retryMillis)
            throws IOException {
        Path temporary =
                destination.resolveSibling(
                        destination.getFileName() + "." + UUID.randomUUID() + ".partial");
        try {
            Files.writeString(
                    temporary,
                    new GsonBuilder().setPrettyPrinting().create().toJson(record) + "\n",
                    StandardCharsets.UTF_8,
                    StandardOpenOption.CREATE_NEW,
                    StandardOpenOption.WRITE);
            retryMove(temporary, destination, mover, retryMillis);
        } finally {
            Files.deleteIfExists(temporary);
        }
    }

    static void moveReplace(Path source, Path destination) throws IOException {
        retryMove(source, destination, AtomicFiles::moveOnce, 2000);
    }

    private static void moveOnce(Path source, Path destination) throws IOException {
        Files.move(
                source,
                destination,
                StandardCopyOption.ATOMIC_MOVE,
                StandardCopyOption.REPLACE_EXISTING);
    }

    private static void retryMove(Path source, Path destination, Mover mover, long retryMillis)
            throws IOException {
        long deadline = System.nanoTime() + TimeUnit.MILLISECONDS.toNanos(Math.max(0, retryMillis));
        while (true) {
            try {
                mover.move(source, destination);
                return;
            } catch (IOException failure) {
                long remaining = deadline - System.nanoTime();
                if (!sharingFailure(failure) || remaining <= 0) {
                    throw failure;
                }
                RETRIES.incrementAndGet();
                try {
                    Thread.sleep(
                            Math.min(25L, Math.max(1L, TimeUnit.NANOSECONDS.toMillis(remaining))));
                } catch (InterruptedException interrupted) {
                    Thread.currentThread().interrupt();
                    InterruptedIOException stopped =
                            new InterruptedIOException("Atomic publication retry interrupted");
                    stopped.initCause(failure);
                    throw stopped;
                }
            }
        }
    }

    private static boolean sharingFailure(IOException failure) {
        if (failure instanceof AccessDeniedException) {
            return true;
        }
        if (!(failure instanceof FileSystemException filesystem)
                || filesystem.getReason() == null) {
            return false;
        }
        String reason = filesystem.getReason().toLowerCase(Locale.ROOT);
        return reason.contains("sharing violation")
                || reason.contains("being used by another process")
                || reason.contains("used by another process")
                || reason.contains("file is locked");
    }
}
