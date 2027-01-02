package com.github.intplex.visualtest;

import java.io.IOException;
import java.nio.channels.FileChannel;
import java.nio.channels.FileLock;
import java.nio.channels.OverlappingFileLockException;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.util.HashSet;
import java.util.Set;
import java.util.UUID;

/**
 * Exclusive runtime ownership lasts through shutdown/publication and is released automatically
 * after a crash.
 */
final class PreviewRuntimeLease implements AutoCloseable {
    static final String FILE_NAME = "worker.lock";
    static final String POLICY = "held-file-lock-v1";
    private static final Set<Path> HELD_PATHS = new HashSet<>();
    private static final Set<Object> HELD_FILES = new HashSet<>();
    private final Path runtime;
    private final Path path;
    private final Object identity;
    private final FileChannel channel;
    private final FileLock lock;
    private final String token = UUID.randomUUID().toString();
    private boolean closed;

    private PreviewRuntimeLease(
            Path runtime, Path path, Object identity, FileChannel channel, FileLock lock) {
        this.runtime = runtime;
        this.path = path;
        this.identity = identity;
        this.channel = channel;
        this.lock = lock;
    }

    static synchronized PreviewRuntimeLease acquire(Path directory) throws IOException {
        Path runtime = directory.toAbsolutePath().normalize();
        PreviewLeaseFiles.require(
                runtime.toRealPath().equals(runtime)
                        && Files.isDirectory(runtime, LinkOption.NOFOLLOW_LINKS),
                "Preview runtime lease requires an owned directory");
        Path path = runtime.resolve(FILE_NAME);
        Object existing =
                Files.exists(path, LinkOption.NOFOLLOW_LINKS)
                        ? PreviewLeaseFiles.identity(path)
                        : null;
        // POSIX closes release every record lock on this inode held by the process.
        // Reject our own duplicate before opening a second descriptor.
        PreviewLeaseFiles.require(
                !HELD_PATHS.contains(path) && (existing == null || !HELD_FILES.contains(existing)),
                "Another preview JVM owns this runtime lease");
        FileChannel channel =
                FileChannel.open(
                        path,
                        StandardOpenOption.CREATE,
                        StandardOpenOption.READ,
                        StandardOpenOption.WRITE);
        try {
            Object identity = PreviewLeaseFiles.identity(path);
            if (existing != null) {
                PreviewLeaseFiles.requireIdentity(path, existing);
            }
            FileLock lock;
            try {
                lock = channel.tryLock();
            } catch (OverlappingFileLockException occupied) {
                throw new IllegalArgumentException(
                        "Another preview JVM owns this runtime lease", occupied);
            }
            PreviewLeaseFiles.require(lock != null, "Another preview JVM owns this runtime lease");
            PreviewRuntimeLease lease =
                    new PreviewRuntimeLease(runtime, path, identity, channel, lock);
            lease.requireHeld(runtime);
            HELD_PATHS.add(path);
            if (identity != null) {
                HELD_FILES.add(identity);
            }
            return lease;
        } catch (Throwable failure) {
            try {
                channel.close();
            } catch (IOException closing) {
                failure.addSuppressed(closing);
            }
            throw failure;
        }
    }

    void requireHeld(Path expectedRuntime) throws IOException {
        PreviewLeaseFiles.require(
                runtime.equals(expectedRuntime.toAbsolutePath().normalize())
                        && channel.isOpen()
                        && lock.isValid()
                        && !lock.isShared()
                        && lock.position() == 0
                        && lock.size() == Long.MAX_VALUE,
                "Preview runtime lease is absent, closed or belongs to another directory");
        PreviewLeaseFiles.requireIdentity(path, identity);
    }

    Path runtime() {
        return runtime;
    }

    String token() {
        return token;
    }

    @Override
    public void close() throws IOException {
        synchronized (PreviewRuntimeLease.class) {
            if (closed) {
                return;
            }
            closed = true;
            try {
                if (lock.isValid()) {
                    lock.close();
                }
            } finally {
                try {
                    channel.close();
                } finally {
                    HELD_PATHS.remove(path);
                    if (identity != null) {
                        HELD_FILES.remove(identity);
                    }
                }
            }
        }
    }
}
