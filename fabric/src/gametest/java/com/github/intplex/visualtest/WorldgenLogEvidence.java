package com.github.intplex.visualtest;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;

import java.io.ByteArrayInputStream;
import java.io.EOFException;
import java.io.IOException;
import java.io.InputStream;
import java.nio.ByteBuffer;
import java.nio.channels.FileChannel;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.NoSuchFileException;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.time.Instant;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HexFormat;
import java.util.List;
import java.util.regex.Pattern;
import java.util.zip.GZIPInputStream;
import java.util.zip.ZipException;

/** Actual owned-runtime log observations survive Log4j's midnight rollover. */
final class WorldgenLogEvidence {
    static final String MARKER = "[TX-WORLDGEN] Active Earth generator:";
    static final int MAX_FILES = 32;
    static final int MAX_FILE_BYTES = 8 * 1024 * 1024;
    static final int MAX_TOTAL_BYTES = 32 * 1024 * 1024;
    static final int MAX_SUMMARIES = 64;
    private static final Pattern LOG_NAME =
            Pattern.compile("(?:latest\\.log|\\d{4}-\\d{2}-\\d{2}-\\d+\\.log(?:\\.gz)?)");

    private WorldgenLogEvidence() {}

    static JsonObject collect(Path run) throws IOException {
        return collect(run, (path, attempt) -> {});
    }

    /**
     * Deterministic rollover injection for file-protocol tests; ordinary callers use collect(run).
     */
    @FunctionalInterface
    interface ReadHook {
        void beforeRead(Path path, int attempt) throws IOException;
    }

    static JsonObject collect(Path run, ReadHook hook) throws IOException {
        Path owned = run.toAbsolutePath().normalize();
        requireUnredirected(owned);
        Path logs = owned.resolve("runtime/logs");
        requireUnredirected(logs);
        String retryReason = null;
        for (int attempt = 0; attempt < 2; attempt++) {
            Scan scan;
            try {
                scan = scan(logs, hook, attempt);
            } catch (NoSuchFileException | EOFException | ZipException transientRollover) {
                if (attempt != 0) {
                    throw transientRollover;
                }
                retryReason = transientRollover.getClass().getSimpleName();
                waitForRollover();
                continue;
            }
            if (scan.summaries().isEmpty() && attempt == 0) {
                retryReason = "summary-not-yet-observed";
                waitForRollover();
                continue;
            }
            return publish(owned, scan, attempt + 1, retryReason);
        }
        throw new IOException("Owned runtime log rollover could not be observed");
    }

    private record Source(Path path, byte[] stored, boolean gzip, JsonArray matches) {}

    private record Scan(int files, JsonArray summaries, List<Source> sources) {}

    private static Scan scan(Path logs, ReadHook hook, int attempt) throws IOException {
        requireUnredirected(logs);
        List<Path> files = new ArrayList<>();
        try (var entries = Files.newDirectoryStream(logs)) {
            for (Path path : entries) {
                if (!LOG_NAME.matcher(path.getFileName().toString()).matches()) {
                    continue;
                }
                if (!Files.isRegularFile(path, LinkOption.NOFOLLOW_LINKS)) {
                    throw new IOException("Runtime log is not a regular owned file: " + path);
                }
                requireUnredirected(path);
                files.add(path);
                if (files.size() > MAX_FILES) {
                    throw new IOException("Owned runtime log file budget exceeded");
                }
            }
        }
        files.sort(Comparator.comparing(path -> path.getFileName().toString()));
        JsonArray summaries = new JsonArray();
        List<Source> sources = new ArrayList<>();
        int total = 0;
        for (Path path : files) {
            hook.beforeRead(path, attempt);
            requireUnredirected(path);
            byte[] stored;
            try (InputStream input = Files.newInputStream(path)) {
                stored = readBounded(input);
            }
            total = addBudget(total, stored.length);
            boolean gzip = path.getFileName().toString().endsWith(".gz");
            byte[] decoded = stored;
            if (gzip) {
                try (InputStream input = new GZIPInputStream(new ByteArrayInputStream(stored))) {
                    decoded = readBounded(input);
                }
                total = addBudget(total, decoded.length);
            }
            JsonArray matches = new JsonArray();
            try (var lines = new String(decoded, StandardCharsets.UTF_8).lines()) {
                var iterator = lines.iterator();
                while (iterator.hasNext()) {
                    String line = iterator.next();
                    if (!line.contains(MARKER)) {
                        continue;
                    }
                    if (line.length() > 65536 || summaries.size() >= MAX_SUMMARIES) {
                        throw new IOException("Worldgen log summary budget exceeded");
                    }
                    summaries.add(line);
                    matches.add(line);
                }
            }
            if (!matches.isEmpty()) {
                sources.add(new Source(path, stored, gzip, matches));
            }
        }
        return new Scan(files.size(), summaries, sources);
    }

    private static JsonObject publish(Path owned, Scan scan, int attempts, String retryReason)
            throws IOException {
        JsonObject result = new JsonObject();
        JsonArray sources = new JsonArray();
        result.addProperty("policy", "owned-runtime-rolled-logs-v1");
        result.addProperty("observedAtUTC", Instant.now().toString());
        result.addProperty(
                "observationPhase",
                "After normal dedicated-server closure; original log files may continue advancing until JVM exit. Retained snapshots identify the exact observed bytes.");
        result.addProperty("scannedFiles", scan.files());
        result.addProperty("collectionAttempts", attempts);
        if (retryReason != null) {
            result.addProperty("retryReason", retryReason);
        }
        result.add("summaries", scan.summaries());
        result.add("sources", sources);
        // Buffer an entire successful scan before publishing immutable snapshots.
        // A rollover retry must never collide with snapshots from a partial scan.
        for (Source observed : scan.sources()) {
            Path archive = owned.resolve("logs/worldgen-summary");
            if (!Files.exists(archive)) {
                Path parent = owned.resolve("logs");
                Files.createDirectories(parent);
                requireUnredirected(parent);
                Files.createDirectory(archive);
            }
            requireUnredirected(archive);
            Path retained = archive.resolve(observed.path().getFileName().toString());
            // Never alter the observed runtime log or overwrite prior observations.
            try (FileChannel channel =
                    FileChannel.open(
                            retained, StandardOpenOption.CREATE_NEW, StandardOpenOption.WRITE)) {
                ByteBuffer bytes = ByteBuffer.wrap(observed.stored());
                while (bytes.hasRemaining()) {
                    channel.write(bytes);
                }
                channel.force(true);
            }
            JsonObject source = new JsonObject();
            source.addProperty("sourcePath", relative(owned, observed.path()));
            source.addProperty("retainedPath", relative(owned, retained));
            source.addProperty("encoding", observed.gzip() ? "gzip" : "plain-utf8");
            source.addProperty("observedBytes", observed.stored().length);
            source.addProperty("observedSha256", sha256(observed.stored()));
            source.add("matchedLines", observed.matches());
            sources.add(source);
        }
        result.addProperty("status", scan.summaries().isEmpty() ? "missing" : "complete");
        return result;
    }

    private static void waitForRollover() throws IOException {
        try {
            Thread.sleep(25);
        } catch (InterruptedException interrupted) {
            Thread.currentThread().interrupt();
            throw new IOException("Interrupted while observing runtime log rollover", interrupted);
        }
    }

    private static int addBudget(int total, int amount) throws IOException {
        if (amount > MAX_TOTAL_BYTES - total) {
            throw new IOException("Owned runtime log byte budget exceeded");
        }
        return total + amount;
    }

    private static byte[] readBounded(InputStream input) throws IOException {
        byte[] bytes = input.readNBytes(MAX_FILE_BYTES + 1);
        if (bytes.length > MAX_FILE_BYTES) {
            throw new IOException("Owned runtime log exceeds its byte budget");
        }
        return bytes;
    }

    private static void requireUnredirected(Path path) throws IOException {
        if (Files.isSymbolicLink(path)
                || !path.toRealPath().equals(path.toAbsolutePath().normalize())) {
            throw new IOException(
                    "Runtime log path is redirected outside its owned spelling: " + path);
        }
    }

    private static String relative(Path root, Path path) {
        return root.relativize(path).toString().replace('\\', '/');
    }

    private static String sha256(byte[] bytes) {
        try {
            return HexFormat.of()
                    .formatHex(java.security.MessageDigest.getInstance("SHA-256").digest(bytes));
        } catch (java.security.NoSuchAlgorithmException impossible) {
            throw new IllegalStateException(impossible);
        }
    }
}
