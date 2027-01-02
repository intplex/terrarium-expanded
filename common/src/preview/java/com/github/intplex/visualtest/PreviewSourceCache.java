package com.github.intplex.visualtest;

import com.google.gson.GsonBuilder;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Set;
import java.util.UUID;

/** An owned preview's downloaded source bytes, pruned only between completed sampling tasks. */
final class PreviewSourceCache {
    static final String MARKER = ".preview-cache-owner.json";
    static final String POLICY = "preview-owned-source-cache-v1";
    private static final Set<String> FAMILIES =
            Set.of("terrarium", "surface_water", "ecoregions", "coastline");
    private final Path runtime;
    private final Path cache;
    private final long maximumBytes;
    private final PreviewRuntimeLease lease;
    private final LinkedHashMap<Path, Long> files = new LinkedHashMap<>();
    private long bytes;
    private long evictedBytes;
    private long evictedFiles;

    PreviewSourceCache(PreviewRuntimeLease lease, long maximumBytes) throws IOException {
        if (maximumBytes < 1) {
            throw new IllegalArgumentException("Source cache budget must be positive");
        }
        this.lease = lease;
        this.runtime = lease.runtime();
        lease.requireHeld(runtime);
        this.cache = this.runtime.resolve("cache");
        this.maximumBytes = maximumBytes;
        require(
                "runtime-data".equals(this.runtime.getFileName().toString()),
                "Preview cache requires its isolated runtime-data directory");
        canonical(this.runtime);
        require(
                Files.isDirectory(this.runtime, LinkOption.NOFOLLOW_LINKS),
                "Preview runtime must be an owned directory");
        Path marker = this.runtime.resolve(MARKER);
        if (Files.exists(marker, LinkOption.NOFOLLOW_LINKS)) {
            marker(); // Historical PID fields are diagnostic; the held runtime lease is
            // authoritative.
        } else {
            // A caller may have created only its regional worker lock before initialization.
            try (var entries = Files.list(this.runtime)) {
                require(
                        entries.allMatch(
                                path -> path.getFileName().toString().equals("worker.lock")),
                        "Existing runtime has no preview cache ownership marker; preserve it and use a new output");
            }
        }
        JsonObject owner =
                PreviewBundleWriter.record("preview-runtime-cache-owner", "source-cache");
        owner.addProperty("policy", POLICY);
        owner.addProperty("runtimeDirectory", this.runtime.toString());
        owner.addProperty("cacheDirectory", cache.toString());
        owner.addProperty("processId", ProcessHandle.current().pid());
        owner.addProperty("ownershipPolicy", PreviewRuntimeLease.POLICY);
        owner.addProperty("leaseToken", lease.token());
        replaceMarker(marker, owner);
        if (Files.exists(cache, LinkOption.NOFOLLOW_LINKS)) {
            canonical(cache);
            List<Path> existing = new ArrayList<>();
            try (var paths = Files.walk(cache)) {
                for (Path path : paths.toList()) {
                    canonical(path);
                    if (downloadedFile(this.runtime, path)) {
                        existing.add(path);
                    }
                }
            }
            existing.sort(
                    Comparator.comparingLong(
                                    (Path path) -> {
                                        try {
                                            return Files.getLastModifiedTime(
                                                            path, LinkOption.NOFOLLOW_LINKS)
                                                    .toMillis();
                                        } catch (IOException failure) {
                                            throw new java.io.UncheckedIOException(failure);
                                        }
                                    })
                            .thenComparing(Path::toString));
            for (Path path : existing) {
                touch(path);
            }
            prune();
        }
    }

    /**
     * Demand inventories supply a small key set; there is no filesystem walk per sampled column or
     * tile.
     */
    JsonObject completedTask(JsonObject inventory) throws IOException {
        assertOwner();
        Path root = cache.resolve("terrarium_expanded");
        for (var item : inventory.getAsJsonArray("records")) {
            JsonObject record = item.getAsJsonObject();
            String family =
                    switch (record.get("dataset").getAsString()) {
                        case "terrarium" -> "terrarium";
                        case "surface-water" -> "surface_water";
                        case "ecoregions" -> "ecoregions";
                        case "osm-coastline-mask" -> "coastline";
                        default -> null;
                    };
            if (family == null) {
                continue;
            }
            String resource = record.get("resource").getAsString();
            require(resource.matches("[0-9]+/[0-9]+"), "Unexpected source tile address");
            int zoom = PreviewPlanes.exactInt(record, "zoom");
            if (family.equals("coastline")) {
                Path namespaces = root.resolve(family);
                if (!Files.exists(namespaces, LinkOption.NOFOLLOW_LINKS)) {
                    continue;
                }
                canonical(namespaces);
                try (var entries = Files.list(namespaces)) {
                    for (Path namespace : entries.toList()) {
                        if (namespace.getFileName().toString().matches("[a-f0-9-]{36}")) {
                            touch(
                                    namespace
                                            .resolve(Integer.toString(zoom))
                                            .resolve(resource + ".bin.gz"));
                            touch(
                                    namespace
                                            .resolve(Integer.toString(zoom))
                                            .resolve(resource + ".bin.gz.part"));
                        }
                    }
                }
            } else {
                Path base = root.resolve(family).resolve(Integer.toString(zoom)).resolve(resource);
                touch(Path.of(base + ".png"), observedBytes(record));
                if (observed(record, "missing")) {
                    touch(Path.of(base + ".png.missing"));
                }
                if (observed(record, "unavailable")) {
                    touch(Path.of(base + ".png.part"));
                }
            }
        }
        prune();
        return statistics();
    }

    JsonObject statistics() {
        JsonObject result = new JsonObject();
        result.addProperty("policy", POLICY);
        result.addProperty("maximumBytes", maximumBytes);
        result.addProperty("retainedBytes", bytes);
        result.addProperty("retainedFiles", files.size());
        result.addProperty("evictedBytes", evictedBytes);
        result.addProperty("evictedFiles", evictedFiles);
        result.addProperty(
                "boundary",
                "After all snapshot/biome work for a completed task; source identities and numeric evidence remain immutable.");
        return result;
    }

    private void touch(Path path) throws IOException {
        touch(path, -1);
    }

    private void touch(Path path, long observedBytes) throws IOException {
        Long previous = files.get(path);
        if (previous != null && observedBytes >= 0) {
            // A consumed source supplies its byte count. Known entries need only an LRU update;
            // canonical containment is checked when discovered and again before deletion.
            files.remove(path);
            files.put(path, observedBytes);
            bytes = Math.addExact(bytes - previous, observedBytes);
            return;
        }
        if (!Files.exists(path, LinkOption.NOFOLLOW_LINKS)) {
            previous = files.remove(path);
            if (previous != null) {
                bytes -= previous;
            }
            return;
        }
        canonical(path);
        require(downloadedFile(runtime, path), "Unrecognized preview source cache file");
        long size = observedBytes >= 0 ? observedBytes : Files.size(path);
        previous = files.remove(path);
        if (previous != null) {
            bytes -= previous;
        }
        files.put(path, size);
        bytes = Math.addExact(bytes, size);
    }

    private static long observedBytes(JsonObject record) {
        if (!record.has("versions") || record.getAsJsonArray("versions").size() != 1) {
            return -1;
        }
        return record.getAsJsonArray("versions").get(0).getAsJsonObject().get("bytes").getAsLong();
    }

    private static boolean observed(JsonObject record, String outcome) {
        if (!record.has("outcomes")) {
            return true;
        }
        for (var value : record.getAsJsonArray("outcomes")) {
            if (outcome.equals(value.getAsString())) {
                return true;
            }
        }
        return false;
    }

    private void prune() throws IOException {
        assertOwner();
        var entries = files.entrySet().iterator();
        while (bytes > maximumBytes && entries.hasNext()) {
            var entry = entries.next();
            Path path = entry.getKey();
            if (!Files.exists(path, LinkOption.NOFOLLOW_LINKS)) {
                bytes -= entry.getValue();
                entries.remove();
                continue;
            }
            canonical(path);
            require(downloadedFile(runtime, path), "Refusing to prune an unrelated file");
            Files.delete(path);
            bytes -= entry.getValue();
            evictedBytes += entry.getValue();
            evictedFiles++;
            entries.remove();
        }
    }

    private JsonObject marker() throws IOException {
        Path path = runtime.resolve(MARKER);
        canonical(path);
        require(
                Files.isRegularFile(path, LinkOption.NOFOLLOW_LINKS)
                        && Files.size(path) <= 16 * 1024,
                "Preview source cache ownership marker is absent or oversized");
        JsonObject owner =
                JsonParser.parseString(Files.readString(path, StandardCharsets.UTF_8))
                        .getAsJsonObject();
        require(
                PreviewPlanes.exactInt(owner, "schemaVersion") == 1
                        && "preview-runtime-cache-owner".equals(owner.get("kind").getAsString())
                        && "source-cache".equals(owner.get("id").getAsString())
                        && POLICY.equals(owner.get("policy").getAsString())
                        && runtime.toString().equals(owner.get("runtimeDirectory").getAsString())
                        && cache.toString().equals(owner.get("cacheDirectory").getAsString()),
                "Preview source cache ownership differs from its isolated directory");
        return owner;
    }

    private void assertOwner() throws IOException {
        lease.requireHeld(runtime);
        JsonObject owner = marker();
        require(
                owner.has("leaseToken")
                        && lease.token().equals(owner.get("leaseToken").getAsString()),
                "Preview cache lease metadata changed");
        canonical(runtime);
        if (Files.exists(cache, LinkOption.NOFOLLOW_LINKS)) {
            canonical(cache);
        }
    }

    static boolean downloadedFile(Path runtime, Path path) {
        Path root = runtime.toAbsolutePath().normalize().resolve("cache/terrarium_expanded");
        Path file = path.toAbsolutePath().normalize();
        if (!file.startsWith(root) || !Files.isRegularFile(file, LinkOption.NOFOLLOW_LINKS)) {
            return false;
        }
        Path relative = root.relativize(file);
        if (relative.getNameCount() < 4 || !FAMILIES.contains(relative.getName(0).toString())) {
            return false;
        }
        boolean coast = relative.getName(0).toString().equals("coastline");
        int offset = coast ? 1 : 0;
        return relative.getNameCount() == 4 + offset
                && (!coast || relative.getName(1).toString().matches("[a-f0-9-]{36}"))
                && relative.getName(1 + offset).toString().matches("[0-9]+")
                && relative.getName(2 + offset).toString().matches("[0-9]+")
                && relative.getFileName()
                        .toString()
                        .matches(
                                coast
                                        ? "[0-9]+\\.bin\\.gz(?:\\.part)?"
                                        : "[0-9]+\\.png(?:\\.missing|\\.part)?");
    }

    private static void replaceMarker(Path marker, JsonObject owner) throws IOException {
        Path temporary = marker.resolveSibling(MARKER + ".tmp-" + UUID.randomUUID());
        try {
            Files.writeString(
                    temporary,
                    new GsonBuilder().setPrettyPrinting().create().toJson(owner) + "\n",
                    StandardCharsets.UTF_8,
                    StandardOpenOption.CREATE_NEW,
                    StandardOpenOption.WRITE);
            AtomicFiles.moveReplace(temporary, marker);
        } finally {
            Files.deleteIfExists(temporary);
        }
    }

    private static void canonical(Path path) throws IOException {
        Path normalized = path.toAbsolutePath().normalize();
        require(normalized.toRealPath().equals(normalized), "Preview cache path was redirected");
    }

    private static void require(boolean condition, String message) {
        if (!condition) {
            throw new IllegalArgumentException(message);
        }
    }
}
