package com.github.intplex.earth.terrain;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;

import java.net.URI;
import java.net.URISyntaxException;
import java.util.Map;
import java.util.TreeMap;
import java.util.TreeSet;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.atomic.LongAdder;

/** Opt-in tool observation. This is not enabled by ordinary terrain generation. */
public final class SourceInputInventory implements AutoCloseable, SourceInputObservation.Observer {
    private final String phase;
    private final Map<Observation, LongAdder> observations = new ConcurrentHashMap<>();
    private final Map<String, String> normalizedProviders = new ConcurrentHashMap<>();
    private final Map<String, IoTotals> ioTimings = new ConcurrentHashMap<>();
    private volatile boolean closed;

    private SourceInputInventory(String phase) {
        this.phase = phase;
    }

    /**
     * One exclusive tool scope per JVM. Start before service/resource initialization, and change
     * phases only between completed batches. Hashes retained while decoding identify later cache
     * hits; pre-existing untracked resource caches remain unknown.
     */
    public static synchronized SourceInputInventory start(String phase) {
        if (phase == null || phase.isBlank()) {
            throw new IllegalArgumentException("Inventory phase is required");
        }
        SourceInputInventory inventory = new SourceInputInventory(phase);
        SourceInputObservation.install(inventory);
        return inventory;
    }

    /** Strip portable credentials, query strings and fragments from provider identity. */
    public static String normalizeProvider(String provider) {
        if (provider == null || provider.isBlank() || provider.equals("unavailable")) {
            return "unavailable";
        }
        try {
            URI uri = URI.create(provider.trim()).normalize();
            if (uri.getHost() == null
                    || !("http".equalsIgnoreCase(uri.getScheme())
                            || "https".equalsIgnoreCase(uri.getScheme()))) {
                return provider.startsWith("classpath:") ? "classpath:" : "unavailable";
            }
            String scheme = uri.getScheme().toLowerCase(java.util.Locale.ROOT);
            int port = uri.getPort();
            if ((scheme.equals("https") && port == 443) || (scheme.equals("http") && port == 80)) {
                port = -1;
            }
            String path = uri.getPath() == null ? "" : uri.getPath().replaceFirst("/+$", "");
            return new URI(
                            scheme,
                            null,
                            uri.getHost().toLowerCase(java.util.Locale.ROOT),
                            port,
                            path,
                            null,
                            null)
                    .toASCIIString();
        } catch (IllegalArgumentException | URISyntaxException exception) {
            return "unavailable";
        }
    }

    @Override
    public void observe(
            SourceInputObservation.Descriptor source,
            String resource,
            String hash,
            long bytes,
            String outcome,
            String origin) {
        if (closed) {
            return;
        }
        String provider =
                source.provider().equals("local-file:") || source.provider().equals("classpath:")
                        ? source.provider()
                        : normalizedProviders.computeIfAbsent(
                                source.provider(), SourceInputInventory::normalizeProvider);
        observations
                .computeIfAbsent(
                        new Observation(
                                new Key(source.dataset(), provider, source.zoom(), resource),
                                hash,
                                bytes,
                                outcome,
                                origin),
                        ignored -> new LongAdder())
                .increment();
    }

    @Override
    public void io(String operation, long elapsedNanos, long bytes, boolean successful) {
        if (closed) {
            return;
        }
        IoTotals totals = ioTimings.computeIfAbsent(operation, ignored -> new IoTotals());
        totals.calls.increment();
        totals.nanos.add(Math.max(0, elapsedNanos));
        totals.bytes.add(Math.max(0, bytes));
        if (!successful) {
            totals.failures.increment();
        }
    }

    public synchronized JsonObject toJson() {
        Map<Key, Entry> entries = new TreeMap<>();
        observations.forEach((observation, count) -> {
            Entry entry = entries.computeIfAbsent(observation.key(), ignored -> new Entry());
            entry.observations += count.sum();
            entry.outcomes.add(observation.outcome());
            entry.origins.add(observation.origin());
            if (observation.hash() != null) {
                entry.versions.put(observation.hash(), observation.bytes());
            }
        });
        JsonObject result = new JsonObject();
        result.addProperty("schemaVersion", 1);
        result.addProperty("kind", "source-input-inventory");
        result.addProperty("id", phase);
        result.addProperty("phase", phase);
        result.addProperty("scope", "conservative-batch");
        result.addProperty(
                "attribution",
                "Demanded source tiles and resources across the batch, including shared snapshots, halo and lake lookups; no per-column attribution. Rejected decoder bytes are also retained conservatively, including prefetch decode failures.");
        result.addProperty("identityPolicy", "sha256-of-exact-decoder-input-bytes-v1");
        result.addProperty("reconstructsBytes", false);
        result.addProperty("perTileEqualitySupported", false);
        JsonArray records = new JsonArray();
        boolean comparable = true;
        int changed = 0, missing = 0;
        for (var item : entries.entrySet()) {
            Key key = item.getKey();
            Entry entry = item.getValue();
            JsonObject record = new JsonObject();
            record.addProperty("id", "input-" + records.size());
            record.addProperty("dataset", key.dataset());
            record.addProperty("provider", key.provider());
            record.addProperty("zoom", key.zoom());
            record.addProperty("resource", key.resource());
            record.addProperty("observations", entry.observations);
            JsonArray versions = new JsonArray();
            for (var version : entry.versions.entrySet()) {
                JsonObject value = new JsonObject();
                value.addProperty("sha256", version.getKey());
                value.addProperty("bytes", version.getValue());
                versions.add(value);
            }
            record.add("versions", versions);
            JsonArray outcomes = new JsonArray();
            entry.outcomes.forEach(outcomes::add);
            record.add("outcomes", outcomes);
            JsonArray origins = new JsonArray();
            entry.origins.forEach(origins::add);
            record.add("origins", origins);
            boolean changedBytes = versions.size() > 1;
            record.addProperty("changedBytes", changedBytes);
            if (changedBytes) {
                changed++;
            }
            if (entry.outcomes.contains("missing") || entry.outcomes.contains("unavailable")) {
                missing++;
            }
            if (changedBytes
                    || versions.size() != 1
                    || !entry.outcomes.equals(java.util.Set.of("decoded"))
                    || key.provider().equals("unavailable")) {
                comparable = false;
            }
            records.add(record);
        }
        result.add("records", records);
        result.addProperty("recordCount", records.size());
        result.addProperty("changedKeys", changed);
        result.addProperty("missingKeys", missing);
        result.addProperty("stableBatchIdentity", comparable && !entries.isEmpty());
        result.addProperty(
                "equalityLimit",
                "Matching stable inventories identify this observed batch only; matching URLs and unobserved inputs cannot establish equality, and hashes cannot reconstruct bytes.");
        JsonObject io = new JsonObject(), operations = new JsonObject();
        new TreeMap<>(ioTimings)
                .forEach((name, totals) -> {
                    JsonObject value = new JsonObject();
                    value.addProperty("calls", totals.calls.sum());
                    value.addProperty("failures", totals.failures.sum());
                    value.addProperty("totalSeconds", totals.nanos.sum() / 1_000_000_000.0);
                    value.addProperty("bytes", totals.bytes.sum());
                    operations.add(name, value);
                });
        io.add("operations", operations);
        io.addProperty(
                "policy",
                "Accumulated operation durations across participating threads, not coordinator wall time. Download, HTTP requests, retry waits, decoder work, cache writes and consumer waits overlap; do not add them. Byte counts describe each named operation, not unique wire totals.");
        result.add("ioTimings", io);
        return result;
    }

    @Override
    public void close() {
        synchronized (this) {
            closed = true;
        }
        SourceInputObservation.remove(this);
    }

    private record Key(String dataset, String provider, int zoom, String resource)
            implements Comparable<Key> {
        @Override
        public int compareTo(Key other) {
            int c = dataset.compareTo(other.dataset);
            if (c != 0) {
                return c;
            }
            c = provider.compareTo(other.provider);
            if (c != 0) {
                return c;
            }
            c = Integer.compare(zoom, other.zoom);
            return c != 0 ? c : resource.compareTo(other.resource);
        }
    }

    private record Observation(Key key, String hash, long bytes, String outcome, String origin) {}

    private static final class IoTotals {
        final LongAdder calls = new LongAdder(),
                failures = new LongAdder(),
                nanos = new LongAdder(),
                bytes = new LongAdder();
    }

    private static final class Entry {
        long observations;
        final Map<String, Long> versions = new TreeMap<>();
        final TreeSet<String> outcomes = new TreeSet<>(), origins = new TreeSet<>();
    }
}
