package com.github.intplex.earth.terrain;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import java.net.URI;
import java.net.URISyntaxException;
import java.util.Map;
import java.util.TreeMap;
import java.util.TreeSet;

/** Opt-in tool observation. This is not enabled by ordinary terrain generation. */
public final class SourceInputInventory implements AutoCloseable, SourceInputObservation.Observer {
    private final String phase;
    private final Map<Key, Entry> entries = new TreeMap<>();
    private final Map<String, String> normalizedProviders = new TreeMap<>();
    private boolean closed;

    private SourceInputInventory(String phase) { this.phase = phase; }

    /**
     * One exclusive tool scope per JVM. Start before service/resource initialization,
     * and change phases only between completed batches. Hashes retained while decoding
     * identify later cache hits; pre-existing untracked resource caches remain unknown.
     */
    public static synchronized SourceInputInventory start(String phase) {
        if (phase == null || phase.isBlank()) throw new IllegalArgumentException("Inventory phase is required");
        SourceInputInventory inventory = new SourceInputInventory(phase);
        SourceInputObservation.install(inventory);
        return inventory;
    }

    /** Strip portable credentials, query strings and fragments from provider identity. */
    public static String normalizeProvider(String provider) {
        if (provider == null || provider.isBlank() || provider.equals("unavailable")) return "unavailable";
        try {
            URI uri = URI.create(provider.trim()).normalize();
            if (uri.getHost() == null || !("http".equalsIgnoreCase(uri.getScheme()) || "https".equalsIgnoreCase(uri.getScheme()))) {
                return provider.startsWith("classpath:") ? "classpath:" : "unavailable";
            }
            String scheme = uri.getScheme().toLowerCase(java.util.Locale.ROOT);
            int port = uri.getPort();
            if ((scheme.equals("https") && port == 443) || (scheme.equals("http") && port == 80)) port = -1;
            String path = uri.getPath() == null ? "" : uri.getPath().replaceFirst("/+$", "");
            return new URI(scheme, null, uri.getHost().toLowerCase(java.util.Locale.ROOT), port, path, null, null).toASCIIString();
        } catch (IllegalArgumentException | URISyntaxException exception) { return "unavailable"; }
    }

    @Override public synchronized void observe(SourceInputObservation.Descriptor source, String resource, String hash, long bytes, String outcome, String origin) {
        if (closed) return;
        String provider = source.provider().equals("local-file:") || source.provider().equals("classpath:")
            ? source.provider() : normalizedProviders.computeIfAbsent(source.provider(), SourceInputInventory::normalizeProvider);
        Key key = new Key(source.dataset(), provider, source.zoom(), resource);
        Entry entry = entries.computeIfAbsent(key, ignored -> new Entry());
        entry.observations++;
        entry.outcomes.add(outcome); entry.origins.add(origin);
        if (hash != null) entry.versions.put(hash, bytes);
    }

    public synchronized JsonObject toJson() {
        JsonObject result = new JsonObject();
        result.addProperty("schemaVersion", 1); result.addProperty("kind", "source-input-inventory");
        result.addProperty("id", phase); result.addProperty("phase", phase);
        result.addProperty("scope", "conservative-batch");
        result.addProperty("attribution", "Demanded source tiles and resources across the batch, including shared snapshots, halo and lake lookups; no per-column attribution. Rejected decoder bytes are also retained conservatively, including prefetch decode failures.");
        result.addProperty("identityPolicy", "sha256-of-exact-decoder-input-bytes-v1");
        result.addProperty("reconstructsBytes", false); result.addProperty("perTileEqualitySupported", false);
        JsonArray records = new JsonArray();
        boolean comparable = true; int changed = 0, missing = 0;
        for (var item : entries.entrySet()) {
            Key key = item.getKey(); Entry entry = item.getValue();
            JsonObject record = new JsonObject(); record.addProperty("id", "input-" + records.size());
            record.addProperty("dataset", key.dataset()); record.addProperty("provider", key.provider());
            record.addProperty("zoom", key.zoom()); record.addProperty("resource", key.resource());
            record.addProperty("observations", entry.observations);
            JsonArray versions = new JsonArray();
            for (var version : entry.versions.entrySet()) {
                JsonObject value = new JsonObject(); value.addProperty("sha256", version.getKey());
                value.addProperty("bytes", version.getValue()); versions.add(value);
            }
            record.add("versions", versions);
            JsonArray outcomes = new JsonArray(); entry.outcomes.forEach(outcomes::add); record.add("outcomes", outcomes);
            JsonArray origins = new JsonArray(); entry.origins.forEach(origins::add); record.add("origins", origins);
            boolean changedBytes = versions.size() > 1; record.addProperty("changedBytes", changedBytes);
            if (changedBytes) changed++;
            if (entry.outcomes.contains("missing") || entry.outcomes.contains("unavailable")) missing++;
            if (changedBytes || versions.size() != 1 || !entry.outcomes.equals(java.util.Set.of("decoded"))
                || key.provider().equals("unavailable")) comparable = false;
            records.add(record);
        }
        result.add("records", records); result.addProperty("recordCount", records.size());
        result.addProperty("changedKeys", changed); result.addProperty("missingKeys", missing);
        result.addProperty("stableBatchIdentity", comparable && !entries.isEmpty());
        result.addProperty("equalityLimit", "Matching stable inventories identify this observed batch only; matching URLs and unobserved inputs cannot establish equality, and hashes cannot reconstruct bytes.");
        return result;
    }

    @Override public void close() {
        synchronized (this) { closed = true; }
        SourceInputObservation.remove(this);
    }

    private record Key(String dataset, String provider, int zoom, String resource) implements Comparable<Key> {
        @Override public int compareTo(Key other) {
            int c = dataset.compareTo(other.dataset); if (c != 0) return c;
            c = provider.compareTo(other.provider); if (c != 0) return c;
            c = Integer.compare(zoom, other.zoom); return c != 0 ? c : resource.compareTo(other.resource);
        }
    }
    private static final class Entry {
        long observations;
        final Map<String, Long> versions = new TreeMap<>();
        final TreeSet<String> outcomes = new TreeSet<>(), origins = new TreeSet<>();
    }
}
