package com.github.intplex.earth.terrain;

import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.HexFormat;

/** Optional tool observer at source-decoding boundaries. No observer is installed by gameplay. */
public final class SourceInputObservation {
    private static volatile Observer active;

    private SourceInputObservation() {}

    static synchronized void install(Observer observer) {
        if (active != null) {
            throw new IllegalStateException("A source inventory scope is already active");
        }
        active = observer;
    }

    static synchronized void remove(Observer observer) {
        if (active == observer) {
            active = null;
        }
    }

    public static boolean enabled() {
        return active != null;
    }

    static Observer current() {
        return active;
    }

    static long ioStarted(Observer scope) {
        return scope == null ? 0 : System.nanoTime();
    }

    static void ioFinished(
            Observer scope, String operation, long started, long bytes, boolean successful) {
        if (scope != null) {
            scope.io(operation, System.nanoTime() - started, bytes, successful);
        }
    }

    static Descriptor descriptor(String dataset, String provider, int zoom) {
        return enabled() ? new Descriptor(dataset, provider, zoom) : null;
    }

    static String sha256(byte[] bytes) {
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(bytes));
        } catch (NoSuchAlgorithmException impossible) {
            throw new IllegalStateException(impossible);
        }
    }

    public static String resource(String dataset, String resource, byte[] bytes) {
        return resourceBytes(dataset, "classpath:", resource, bytes);
    }

    public static String resourceBytes(
            String dataset, String provider, String resource, byte[] bytes) {
        Observer scope = active;
        if (scope == null) {
            return null;
        }
        String hash = bytes == null ? null : sha256(bytes);
        scope.observe(
                new Descriptor(dataset, provider, -1),
                resource,
                hash,
                bytes == null ? -1 : bytes.length,
                bytes == null ? "missing" : "decoded",
                "resource");
        return hash;
    }

    public static void resourceIdentity(String dataset, String resource, String hash, long length) {
        resourceIdentity(dataset, "classpath:", resource, hash, length);
    }

    public static void resourceIdentity(
            String dataset, String provider, String resource, String hash, long length) {
        Observer scope = active;
        if (scope != null) {
            scope.observe(
                    new Descriptor(dataset, provider, -1),
                    resource,
                    hash,
                    length,
                    hash == null ? "identity-unavailable" : "decoded",
                    "resource-memory");
        }
    }

    interface Observer {
        void observe(
                Descriptor source,
                String resource,
                String hash,
                long bytes,
                String outcome,
                String origin);

        /** Accumulated operation time; concurrent operations and nested waits overlap. */
        default void io(String operation, long elapsedNanos, long bytes, boolean successful) {}

        default void observe(
                Descriptor source, TileKey key, Identity identity, String outcome, String origin) {
            if (source != null) {
                observe(
                        source,
                        key.x() + "/" + key.y(),
                        identity == null ? null : identity.sha256(),
                        identity == null ? -1 : identity.bytes(),
                        outcome,
                        origin);
            }
        }
    }

    record Descriptor(String dataset, String provider, int zoom) {}

    record Identity(String sha256, long bytes) {}
}
