package com.github.intplex.visualtest;

import com.github.intplex.earth.terrain.EarthGenerationProfile;
import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.Comparator;
import java.util.HexFormat;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Reuses complete on-disk cache snapshots without claiming which tiles Minecraft consumed. */
final class RegionCacheFiles {
    private static final String CACHE = "runtime/cache/terrarium_expanded";
    private static final String INITIALIZATION_REGISTRY =
            "terrain/bad_tile_registry/registry-v1-[A-Za-z0-9_-]{43}\\.bin";

    private RegionCacheFiles() {}

    static Session restore(Path projectRoot, Path runDirectory, JsonObject biomeSource)
            throws IOException {
        return restore(projectRoot, runDirectory, biomeSource, true);
    }

    /**
     * Map-only runs may reuse existing source bytes without retaining another cumulative snapshot.
     */
    static Session restore(
            Path projectRoot,
            Path runDirectory,
            JsonObject biomeSource,
            boolean publishSharedSnapshot)
            throws IOException {
        Path project = projectRoot.toRealPath();
        Path run = runDirectory.toAbsolutePath().normalize();
        if (!run.getParent().equals(project.resolve("build/visual-tests"))
                || !run.toRealPath().equals(run)) {
            throw new IOException("Cache session must belong to a real owned visual-test run");
        }
        JsonObject sources = sources(biomeSource);
        String identity = digest(sources.toString());
        Path shared = project.resolve("build/visual-test-cache").resolve(identity);
        Files.createDirectories(shared);
        if (!shared.toRealPath().equals(shared)) {
            throw new IOException("Shared cache path is redirected");
        }
        Path cache = run.resolve(CACHE);
        if (Files.exists(cache, LinkOption.NOFOLLOW_LINKS)) {
            validateInitializationCache(cache);
        }
        Files.createDirectories(cache);
        JsonArray restoredFrom = new JsonArray();
        try (var entries = Files.list(shared)) {
            for (Path candidate :
                    entries.filter(Files::isDirectory).sorted(Comparator.reverseOrder()).toList()) {
                Path receipt = candidate.resolve("complete.json");
                if (!Files.isRegularFile(receipt)) {
                    continue;
                }
                JsonObject record = readObject(receipt);
                if (!record.has("sourceIdentity")
                        || !identity.equals(record.get("sourceIdentity").getAsString())) {
                    continue;
                }
                verifySnapshot(candidate.resolve("cache"), record);
                copyTree(candidate.resolve("cache"), cache, true);
                restoredFrom.add(project.relativize(candidate).toString().replace('\\', '/'));
                break;
            }
        }
        // Stage 1 retained genuine online caches before the shared cache existed.
        // Import only completed evidence with explicitly recorded matching URLs.
        if (restoredFrom.isEmpty()) {
            Path runs = project.resolve("build/visual-tests");
            try (var entries = Files.list(runs)) {
                for (Path candidate :
                        entries.filter(Files::isDirectory)
                                .sorted(Comparator.reverseOrder())
                                .toList()) {
                    Path foundation = candidate.resolve("foundation.json");
                    if (candidate.equals(run) || !Files.isRegularFile(foundation)) {
                        continue;
                    }
                    JsonObject record;
                    try {
                        record = readObject(foundation);
                    } catch (RuntimeException | IOException invalid) {
                        continue;
                    }
                    if (!record.has("status")
                            || !record.get("status").getAsString().equals("complete")) {
                        continue;
                    }
                    JsonObject profile =
                            record.has("world")
                                            && record.getAsJsonObject("world").has("earth_profile")
                                    ? record.getAsJsonObject("world")
                                            .getAsJsonObject("earth_profile")
                                    : null;
                    if (profile == null
                            || !hasSources(profile)
                            || !sources(profile).equals(sources)) {
                        continue;
                    }
                    Path previous = candidate.resolve(CACHE);
                    if (!Files.isDirectory(previous)) {
                        continue;
                    }
                    copyTree(previous, cache, true);
                    restoredFrom.add(project.relativize(candidate).toString().replace('\\', '/'));
                    break;
                }
            }
        }
        Session session =
                new Session(
                        project,
                        run,
                        cache,
                        shared,
                        identity,
                        sources,
                        restoredFrom,
                        snapshot(cache, null),
                        publishSharedSnapshot);
        FoundationFiles.writeRecord(run.resolve("cache-session.json"), session.receipt(null));
        return session;
    }

    static JsonObject sources(JsonObject source) {
        JsonObject result = new JsonObject();
        result.addProperty(
                "terrain_base_url",
                endpoint(
                        source,
                        "terrain_base_url",
                        "terrainBaseUrl",
                        EarthGenerationProfile.DEFAULT_TERRAIN_BASE_URL));
        result.addProperty(
                "biomes_base_url",
                endpoint(
                        source,
                        "biomes_base_url",
                        "biomesBaseUrl",
                        EarthGenerationProfile.DEFAULT_BIOMES_BASE_URL));
        result.addProperty(
                "surface_water_base_url",
                endpoint(
                        source,
                        "surface_water_base_url",
                        "surfaceWaterBaseUrl",
                        EarthGenerationProfile.DEFAULT_SURFACE_WATER_BASE_URL));
        result.addProperty(
                "coastline_base_url",
                endpoint(
                                source,
                                "coastline_base_url",
                                "coastlineBaseUrl",
                                EarthGenerationProfile.DEFAULT_COASTLINE_BASE_URL)
                        .replaceFirst("/+$", ""));
        return result;
    }

    private static boolean hasSources(JsonObject source) {
        return source.has("terrainBaseUrl")
                && source.has("biomesBaseUrl")
                && source.has("surfaceWaterBaseUrl")
                && source.has("coastlineBaseUrl");
    }

    private static String endpoint(JsonObject source, String key, String camel, String fallback) {
        String value =
                source.has(key)
                        ? source.get(key).getAsString()
                        : source.has(camel) ? source.get(camel).getAsString() : fallback;
        value = value.trim();
        // Match the production profile's exact single trailing slash normalization.
        return value.endsWith("/") ? value.substring(0, value.length() - 1) : value;
    }

    private static String digest(String value) {
        try {
            return HexFormat.of()
                    .formatHex(
                            MessageDigest.getInstance("SHA-256")
                                    .digest(value.getBytes(StandardCharsets.UTF_8)));
        } catch (NoSuchAlgorithmException impossible) {
            throw new IllegalStateException(impossible);
        }
    }

    private static JsonObject readObject(Path file) throws IOException {
        return JsonParser.parseString(Files.readString(file)).getAsJsonObject();
    }

    /** The mod initializes its memoized recovery registry before the GameTest starts. */
    private static void validateInitializationCache(Path cache) throws IOException {
        if (!Files.isDirectory(cache, LinkOption.NOFOLLOW_LINKS)) {
            throw new IOException("Runtime cache is not a regular directory");
        }
        try (var paths = Files.walk(cache)) {
            for (Path path : paths.toList()) {
                if (!path.toRealPath().equals(path.toAbsolutePath().normalize())) {
                    throw new IOException("Initial runtime cache path is redirected: " + path);
                }
                String relative = cache.relativize(path).toString().replace('\\', '/');
                boolean directory =
                        Files.isDirectory(path, LinkOption.NOFOLLOW_LINKS)
                                && (relative.isEmpty()
                                        || relative.equals("terrain")
                                        || relative.equals("terrain/bad_tile_registry"));
                boolean registry =
                        Files.isRegularFile(path, LinkOption.NOFOLLOW_LINKS)
                                && relative.matches(INITIALIZATION_REGISTRY);
                if (!directory && !registry) {
                    throw new IOException(
                            "Cannot restore cache over existing runtime data: " + relative);
                }
            }
        }
    }

    private static void verifySnapshot(Path root, JsonObject receipt) throws IOException {
        if (!receipt.has("files") || !receipt.get("files").isJsonArray()) {
            throw new IOException("Shared snapshot has no file inventory");
        }
        Map<String, String> expected = new LinkedHashMap<>();
        receipt.getAsJsonArray("files")
                .forEach(value -> {
                    JsonObject file = value.getAsJsonObject();
                    expected.put(file.get("path").getAsString(), file.get("sha256").getAsString());
                });
        for (Path file : files(root)) {
            String relative = root.relativize(file).toString().replace('\\', '/');
            if (!FoundationFiles.sha256(file).equals(expected.remove(relative))) {
                throw new IOException("Shared snapshot hash mismatch: " + relative);
            }
        }
        if (!expected.isEmpty()) {
            throw new IOException("Shared snapshot is missing inventoried files");
        }
    }

    private static List<Path> files(Path root) throws IOException {
        if (!Files.isDirectory(root, LinkOption.NOFOLLOW_LINKS)) {
            return List.of();
        }
        if (!root.toRealPath().equals(root.toAbsolutePath().normalize())) {
            throw new IOException("Cache root is redirected: " + root);
        }
        try (var paths = Files.walk(root)) {
            List<Path> result =
                    paths.filter(path -> Files.isRegularFile(path, LinkOption.NOFOLLOW_LINKS))
                            .filter(path ->
                                    !path.getFileName().toString().endsWith(".part")
                                            && !path.getFileName().toString().endsWith(".partial"))
                            .sorted(Comparator.comparing(Path::toString))
                            .toList();
            for (Path path : result) {
                if (!path.toRealPath().equals(path.toAbsolutePath().normalize())) {
                    throw new IOException("Cache file is redirected: " + path);
                }
            }
            return result;
        }
    }

    private static void copyTree(Path source, Path destination) throws IOException {
        copyTree(source, destination, false);
    }

    private static void copyTree(Path source, Path destination, boolean preserveInitialization)
            throws IOException {
        for (Path file : files(source)) {
            Path relative = source.relativize(file);
            Path target = destination.resolve(relative);
            Files.createDirectories(target.getParent());
            if (!target.getParent()
                    .toRealPath()
                    .equals(target.getParent().toAbsolutePath().normalize())) {
                throw new IOException("Cache copy destination is redirected: " + target);
            }
            if (Files.isSymbolicLink(target)) {
                throw new IOException("Cache copy destination is a symbolic link: " + target);
            }
            // Keep the current process's initialized registry bytes. A cached
            // registry with the same content-derived name is only a memoization
            // optimization; replacing the file underneath its active owner is
            // unnecessary. Tiles and missing markers were rejected above.
            if (preserveInitialization
                    && relative.toString().replace('\\', '/').matches(INITIALIZATION_REGISTRY)
                    && Files.isRegularFile(target, LinkOption.NOFOLLOW_LINKS)) {
                continue;
            }
            Files.copy(file, target, StandardCopyOption.REPLACE_EXISTING);
        }
    }

    private static JsonArray snapshot(Path cache, Map<String, String> before) throws IOException {
        JsonArray items = new JsonArray();
        for (Path path : files(cache)) {
            String relative = cache.relativize(path).toString().replace('\\', '/');
            String hash = FoundationFiles.sha256(path);
            JsonObject item = new JsonObject();
            item.addProperty("path", relative);
            item.addProperty("sha256", hash);
            item.addProperty("bytes", Files.size(path));
            boolean missing = relative.endsWith(".missing");
            item.addProperty(
                    "kind",
                    missing
                            ? "known-missing-marker"
                            : relative.endsWith(".png") ? "tile" : "recovery-or-cache-metadata");
            String[] address = relative.split("/");
            if (address.length == 4 && (relative.endsWith(".png") || missing)) {
                try {
                    item.addProperty("layer", address[0]);
                    item.addProperty("z", Integer.parseInt(address[1]));
                    item.addProperty("x", Integer.parseInt(address[2]));
                    item.addProperty("y", Integer.parseInt(address[3].split("\\.")[0]));
                } catch (NumberFormatException ignored) {
                }
            }
            item.addProperty(
                    "originObservation",
                    before == null
                            ? "present-before-world-start"
                            : hash.equals(before.get(relative))
                                    ? "unchanged-from-restored-cache"
                                    : before.containsKey(relative)
                                            ? "changed-during-run"
                                            : "first-observed-after-run");
            items.add(item);
        }
        return items;
    }

    static final class Session {
        private final Path project;
        private final Path run;
        private final Path cache;
        private final Path shared;
        private final String identity;
        private final JsonObject sources;
        private final JsonArray restoredFrom;
        private final JsonArray before;
        private final boolean publishSharedSnapshot;
        private JsonObject finished;

        private Session(
                Path project,
                Path run,
                Path cache,
                Path shared,
                String identity,
                JsonObject sources,
                JsonArray restoredFrom,
                JsonArray before,
                boolean publishSharedSnapshot) {
            this.project = project;
            this.run = run;
            this.cache = cache;
            this.shared = shared;
            this.identity = identity;
            this.sources = sources;
            this.restoredFrom = restoredFrom;
            this.before = before;
            this.publishSharedSnapshot = publishSharedSnapshot;
        }

        private JsonObject receipt(JsonArray after) {
            JsonObject result = new JsonObject();
            result.addProperty("mode", "online-cache");
            result.addProperty("sourceIdentity", identity);
            result.add("sources", sources.deepCopy());
            result.addProperty(
                    "observation",
                    "Conservative on-disk cache snapshot; includes prefetch, startup and recovery dependencies. It is not an exact consumed-tile list or a request/acquisition log.");
            result.add("restoredFrom", restoredFrom.deepCopy());
            result.add("before", before.deepCopy());
            if (after != null) {
                result.add("after", after);
            }
            result.addProperty("completeness", after == null ? "started" : "snapshot-complete");
            result.addProperty(
                    "sharedSnapshotPublication",
                    publishSharedSnapshot
                            ? after == null ? "pending" : "requested"
                            : "not-requested");
            if (!publishSharedSnapshot) {
                result.addProperty(
                        "sharedSnapshotPolicy",
                        "Map-only mode reuses existing complete snapshots but publishes no new shared cache copy. Newly acquired source bytes remain temporary; recorded hashes do not retain those bytes or certify replay.");
            }
            return result;
        }

        /** Observe bytes without publishing or closing the shared cache session. */
        JsonObject observe() throws IOException {
            Map<String, String> hashes = new LinkedHashMap<>();
            before.forEach(value ->
                    hashes.put(
                            value.getAsJsonObject().get("path").getAsString(),
                            value.getAsJsonObject().get("sha256").getAsString()));
            return receipt(snapshot(cache, hashes));
        }

        JsonObject finish() throws IOException {
            if (finished != null) {
                return finished.deepCopy();
            }
            Map<String, String> hashes = new LinkedHashMap<>();
            before.forEach(value ->
                    hashes.put(
                            value.getAsJsonObject().get("path").getAsString(),
                            value.getAsJsonObject().get("sha256").getAsString()));
            JsonArray after = snapshot(cache, hashes);
            JsonObject result = receipt(after);
            if (publishSharedSnapshot) {
                Path published = shared.resolve(run.getFileName().toString());
                Files.createDirectory(published);
                copyTree(cache, published.resolve("cache"));
                JsonObject complete = new JsonObject();
                complete.addProperty("sourceIdentity", identity);
                complete.addProperty("runId", run.getFileName().toString());
                complete.add("files", after.deepCopy());
                FoundationFiles.writeRecord(published.resolve("complete.json"), complete);
                result.addProperty(
                        "sharedSnapshot",
                        project.relativize(published).toString().replace('\\', '/'));
                result.addProperty("sharedSnapshotPublication", "complete");
            }
            FoundationFiles.writeRecord(run.resolve("cache-session.json"), result);
            finished = result;
            return result.deepCopy();
        }
    }
}
