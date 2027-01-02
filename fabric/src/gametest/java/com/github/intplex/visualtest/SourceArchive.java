package com.github.intplex.visualtest;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HexFormat;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;

/** Bounded failed-run evidence from candidate cache files; never an exact consumed-data claim. */
final class SourceArchive {
    static final long MAX_BYTES = 32L * 1024 * 1024;
    static final int MAX_FILES = 256;
    private static final long MAX_METADATA_BYTES = 1024 * 1024;
    private static final long MAX_PAYLOAD_BYTES = MAX_BYTES - MAX_METADATA_BYTES;
    private static final int MAX_SKIPPED_DETAILS = 1024;
    private static final int MAX_UNCHANGED_TILES = 16;
    private static final String CACHE = "runtime/cache/terrarium_expanded";
    private static final String ARCHIVE = "data/source-archive";
    private static final String POLICY = "bounded-conservative-source-archive-v1";

    private SourceArchive() {}

    static JsonObject archive(Path runDirectory, JsonObject data) throws IOException {
        Path run = runDirectory.toAbsolutePath().normalize();
        if (!run.toRealPath().equals(run)) {
            throw new IOException("Source archive run must not be redirected");
        }
        JsonObject result = new JsonObject();
        result.addProperty("schemaVersion", 1);
        result.addProperty("policyVersion", POLICY);
        result.addProperty("path", ARCHIVE);
        result.addProperty("sourceCachePath", CACHE);
        result.addProperty("maxBytes", MAX_BYTES);
        result.addProperty("maxFiles", MAX_FILES);
        result.addProperty("maxPayloadBytes", MAX_PAYLOAD_BYTES);
        result.addProperty("metadataBudgetBytes", MAX_METADATA_BYTES);
        result.addProperty("maxUnchangedTiles", MAX_UNCHANGED_TILES);
        result.addProperty("exactConsumptionKnown", false);
        result.addProperty(
                "selection",
                "Conservative after-run cache candidates only: first-observed/changed missing markers, first-observed/changed PNG tiles, unchanged missing markers, then at most 16 unchanged PNG candidates. Stable relative-path ordering; at most 256 files and 32 MiB. Excludes recovery registries and all source URLs.");
        result.addProperty(
                "missingMarkerPolicy",
                "Original marker hash retained; archived marker keeps only numeric HTTP status. URI and all other marker text removed to avoid portable credentials. PNG bytes are preserved exactly.");
        if (data != null
                && data.has("sourceIdentity")
                && text(data, "sourceIdentity").matches("[0-9a-f]{64}")) {
            result.add("sourceIdentity", data.get("sourceIdentity"));
        }
        Path cache = run.resolve(CACHE), destination = run.resolve(ARCHIVE);
        if (data == null
                || !data.has("after")
                || !data.get("after").isJsonArray()
                || !Files.isDirectory(cache, LinkOption.NOFOLLOW_LINKS)) {
            result.addProperty("status", "unavailable");
            result.addProperty("reason", "No completed candidate cache snapshot is available");
            return result;
        }
        if (!cache.toRealPath().equals(cache)) {
            throw new IOException("Source archive cache must not be redirected");
        }
        if (Files.exists(destination, LinkOption.NOFOLLOW_LINKS)) {
            result.addProperty("status", "unavailable");
            result.addProperty("reason", "An earlier archive already exists and was preserved");
            return result;
        }
        Files.createDirectories(destination);
        if (!destination.toRealPath().equals(destination)) {
            throw new IOException("Source archive destination must not be redirected");
        }
        Map<String, Candidate> unique = new TreeMap<>();
        for (JsonElement value : data.getAsJsonArray("after")) {
            if (!value.isJsonObject()) {
                continue;
            }
            JsonObject file = value.getAsJsonObject();
            String path = text(file, "path"), hash = text(file, "sha256");
            // Only numeric tile-address paths can enter the portable archive.
            // Arbitrary cache metadata can contain endpoints or credentials.
            if (!path.matches(
                            "(?:terrarium|ecoregions|surface_water)/[0-9]{1,2}/[0-9]{1,10}/[0-9]{1,10}\\.png(?:\\.missing)?")
                    || !hash.matches("[0-9a-f]{64}")) {
                continue;
            }
            String origin = text(file, "originObservation");
            if (!List.of(
                            "first-observed-after-run",
                            "changed-during-run",
                            "unchanged-from-restored-cache")
                    .contains(origin)) {
                origin = "unclassified-candidate";
            }
            unique.putIfAbsent(path, new Candidate(path, hash, origin, path.endsWith(".missing")));
        }
        List<Candidate> candidates = new ArrayList<>(unique.values());
        candidates.sort(
                Comparator.comparingInt(SourceArchive::priority).thenComparing(Candidate::path));
        JsonArray files = new JsonArray(), skipped = new JsonArray();
        long retainedBytes = 0;
        int unchangedTiles = 0, skippedCount = 0;
        for (Candidate candidate : candidates) {
            String reason = null;
            Path source = cache.resolve(candidate.path).normalize();
            boolean unchangedTile = !candidate.missing && !candidate.observedDuringRun();
            if (files.size() >= MAX_FILES) {
                reason = "file-count-limit";
            } else if (unchangedTile && unchangedTiles >= MAX_UNCHANGED_TILES) {
                reason = "unchanged-candidate-sample-limit";
            } else if (!source.startsWith(cache)
                    || !Files.isRegularFile(source, LinkOption.NOFOLLOW_LINKS)
                    || !source.toRealPath().equals(source)) {
                reason = "missing-or-redirected-source";
            } else {
                long size = Files.size(source), available = MAX_PAYLOAD_BYTES - retainedBytes;
                if (size > available || size > (candidate.missing ? 16384 : MAX_BYTES)) {
                    reason = "byte-budget-or-marker-size-limit";
                } else {
                    byte[] original;
                    try (var input = Files.newInputStream(source)) {
                        original = input.readNBytes(Math.toIntExact(available + 1));
                    }
                    if (original.length > available) {
                        reason = "source-grew-beyond-byte-budget";
                    } else if (!sha256(original).equals(candidate.sha256)) {
                        reason = "source-changed-after-cache-snapshot";
                    } else {
                        byte[] retained = candidate.missing ? sanitizedMarker(original) : original;
                        Path target = destination.resolve(candidate.path);
                        Files.createDirectories(target.getParent());
                        if (!target.getParent().toRealPath().equals(target.getParent())) {
                            throw new IOException("Source archive target must not be redirected");
                        }
                        Files.write(target, retained, StandardOpenOption.CREATE_NEW);
                        JsonObject item = new JsonObject();
                        item.addProperty("path", ARCHIVE + "/" + candidate.path);
                        item.addProperty("sourcePath", CACHE + "/" + candidate.path);
                        item.addProperty("sourceSha256", candidate.sha256);
                        item.addProperty("sha256", sha256(retained));
                        item.addProperty("bytes", retained.length);
                        item.addProperty("originObservation", candidate.origin);
                        item.addProperty(
                                "kind",
                                candidate.missing
                                        ? "sanitized-known-missing-marker"
                                        : "candidate-tile");
                        item.addProperty("byteIdenticalToCache", !candidate.missing);
                        files.add(item);
                        retainedBytes += retained.length;
                        if (unchangedTile) {
                            unchangedTiles++;
                        }
                    }
                }
            }
            if (reason != null) {
                skippedCount++;
                if (skipped.size() < MAX_SKIPPED_DETAILS) {
                    JsonObject item = new JsonObject();
                    item.addProperty("sourcePath", CACHE + "/" + candidate.path);
                    item.addProperty("reason", reason);
                    skipped.add(item);
                }
            }
        }
        result.addProperty("status", skippedCount == 0 ? "complete" : "partial");
        result.addProperty(
                "completeness",
                "Selection completed within declared bounds; even complete means candidate selection only, not complete world-input reproduction");
        result.addProperty("candidateFiles", candidates.size());
        result.addProperty("retainedFiles", files.size());
        result.addProperty("retainedBytes", retainedBytes);
        result.addProperty("skippedFiles", skippedCount);
        result.addProperty("omittedSkippedDetails", skippedCount - skipped.size());
        result.add("files", files);
        result.add("skipped", skipped);
        long metadataBytes =
                new com.google.gson.GsonBuilder()
                                .setPrettyPrinting()
                                .create()
                                .toJson(result)
                                .getBytes(StandardCharsets.UTF_8)
                                .length
                        + 1L;
        if (metadataBytes > MAX_METADATA_BYTES) {
            throw new IOException("Source archive metadata exceeds reserved budget");
        }
        FoundationFiles.writeRecord(destination.resolve("archive.json"), result);
        return result;
    }

    private record Candidate(String path, String sha256, String origin, boolean missing) {
        boolean observedDuringRun() {
            return origin.equals("first-observed-after-run") || origin.equals("changed-during-run");
        }
    }

    private static int priority(Candidate candidate) {
        return candidate.observedDuringRun()
                ? candidate.missing ? 0 : 1
                : candidate.missing ? 2 : 3;
    }

    private static byte[] sanitizedMarker(byte[] original) {
        String status =
                new String(original, StandardCharsets.UTF_8)
                        .lines()
                        .filter(line -> line.matches("status=[0-9]{3}"))
                        .findFirst()
                        .orElse("status=unknown");
        return (status + "\nuri=redacted\n").getBytes(StandardCharsets.UTF_8);
    }

    private static String text(JsonObject value, String key) {
        return value.has(key) && value.get(key).isJsonPrimitive()
                ? value.get(key).getAsString()
                : "";
    }

    private static String sha256(byte[] bytes) {
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(bytes));
        } catch (NoSuchAlgorithmException impossible) {
            throw new IllegalStateException(impossible);
        }
    }
}
