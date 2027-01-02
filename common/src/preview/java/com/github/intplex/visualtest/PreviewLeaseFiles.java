package com.github.intplex.visualtest;

import java.io.IOException;
import java.nio.channels.FileChannel;
import java.nio.channels.OverlappingFileLockException;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.nio.file.attribute.BasicFileAttributes;
import java.util.Objects;

/** Persistent lock files keep the same identity while an operating-system lease is held. */
final class PreviewLeaseFiles {
    private PreviewLeaseFiles() {}

    static Object identity(Path path) throws IOException {
        Path normalized = path.toAbsolutePath().normalize();
        require(normalized.toRealPath().equals(normalized), "Preview lease path was redirected");
        var attributes =
                Files.readAttributes(
                        normalized, BasicFileAttributes.class, LinkOption.NOFOLLOW_LINKS);
        require(attributes.isRegularFile(), "Preview lease must be a regular file");
        return attributes.fileKey();
    }

    static void requireIdentity(Path path, Object expected) throws IOException {
        require(Objects.equals(identity(path), expected), "Preview lease file was replaced");
    }

    /**
     * Exclusive byte-zero locks used by Python overlap this whole-file probe on Windows and Linux.
     */
    static void requireHeld(Path path) throws IOException {
        Object identity = identity(path);
        boolean held;
        try (var channel =
                FileChannel.open(path, StandardOpenOption.READ, StandardOpenOption.WRITE)) {
            try (var probe = channel.tryLock()) {
                held = probe == null;
            } catch (OverlappingFileLockException sameJvm) {
                held = true;
            }
        }
        requireIdentity(path, identity);
        require(held, "Preview controller lease is not held; refusing an orphaned JVM launch");
    }

    static void require(boolean condition, String message) {
        if (!condition) {
            throw new IllegalArgumentException(message);
        }
    }
}
