package com.github.intplex.earth.terrain;

import com.github.intplex.earth.EarthGenConfig;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import java.io.IOException;
import java.lang.ref.WeakReference;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.file.AtomicMoveNotSupportedException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.time.Duration;
import java.util.List;
import java.util.Objects;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionException;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ConcurrentMap;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.ThreadFactory;

final class RemotePngTileStore<T extends WeightedCacheValue> {
    private static final Logger LOGGER = LoggerFactory.getLogger("terrarium_expanded.worldgen");
    private static final String MISSING_TILE_SUFFIX = ".missing";
    static final long DEFAULT_MEMORY_CACHE_MAX_WEIGHT_BYTES = 32L * 1024L * 1024L;
    static final int DEFAULT_PREFETCH_RADIUS = 1;
    static final int DEFAULT_IO_THREADS = 2;
    static final int DEFAULT_MAX_FETCH_ATTEMPTS = TileRetryPolicy.MAX_ATTEMPTS;
    static final Duration DEFAULT_CONNECT_TIMEOUT = Duration.ofSeconds(4);
    static final Duration DEFAULT_REQUEST_TIMEOUT = Duration.ofSeconds(8);

    private final Path diskCacheRoot;
    private final ExecutorService executor;
    private final TileFetcher downloader;
    private final TileDecoder<T> decoder;
    private final TileValidator tileValidator;
    private final Format format;
    private final int prefetchRadius;
    private final SourceInputObservation.Descriptor sourceDescriptor;
    private final ConcurrentMap<TileKey, CachedIdentity> sourceIdentities;

    private final MemoryWeightedCache<T> memoryCache;
    private final ConcurrentMap<TileKey, CompletableFuture<T>> inFlight;
    private final Object lifecycleLock = new Object();
    private volatile boolean closed;

    RemotePngTileStore(StoreConfig<T> config) {
        this(config, Format.PNG);
    }

    // Both datasets share request deduplication, atomic writes, retries and cache eviction.
    // Only PNG datasets can have a permanently absent tile (surface water).
    enum Format {
        PNG(".png"),
        COASTLINE(".bin.gz");

        final String suffix;

        Format(String suffix) {
            this.suffix = suffix;
        }
    }

    RemotePngTileStore(StoreConfig<T> config, Format format) {
        this(config, format, null);
    }

    RemotePngTileStore(StoreConfig<T> config, SourceInputObservation.Descriptor sourceDescriptor) {
        this(config, Format.PNG, sourceDescriptor);
    }

    RemotePngTileStore(
            StoreConfig<T> config,
            Format format,
            SourceInputObservation.Descriptor sourceDescriptor) {
        Objects.requireNonNull(config, "config");
        this.format = Objects.requireNonNull(format, "format");
        this.diskCacheRoot = config.diskCacheRoot();
        this.executor = config.executor();
        this.downloader = config.downloader();
        this.decoder = config.decoder();
        this.tileValidator = config.tileValidator();
        this.prefetchRadius = config.prefetchRadius();
        this.sourceDescriptor = sourceDescriptor;
        this.sourceIdentities = sourceDescriptor == null ? null : new ConcurrentHashMap<>();
        this.memoryCache =
                new MemoryWeightedCache<>(
                        config.memoryCacheMaxWeightBytes(), config.memoryCacheTtlSeconds());
        this.inFlight = new ConcurrentHashMap<>();
    }

    T requireTile(TileKey key) {
        requireOpen();
        T cached = memoryCache.get(key);
        if (cached != null) {
            observe(SourceInputObservation.current(), key, cached, null, true);
            return cached;
        }

        T loaded = getOrLoad(key);
        prefetchNeighbors(key);
        return loaded;
    }

    CompletableFuture<T> requireTileAsync(TileKey key) {
        SourceInputObservation.Observer scope = SourceInputObservation.current();
        if (closed) {
            return CompletableFuture.failedFuture(closedException());
        }
        T cached = memoryCache.get(key);
        if (cached != null) {
            observe(scope, key, cached, null, true);
            return CompletableFuture.completedFuture(cached);
        }
        // This dependent future belongs to the caller. Cancelling it must not
        // cancel the shared load used by other callers and prefetches.
        CompletableFuture<T> load = getOrStartLoad(key);
        if (scope != null && sourceDescriptor != null) {
            load = load.whenComplete((tile, failure) -> observe(scope, key, tile, failure, false));
        }
        return load.thenApply(tile -> {
            prefetchNeighbors(key);
            return tile;
        });
    }

    T getOrLoad(TileKey key) {
        SourceInputObservation.Observer scope = SourceInputObservation.current();
        requireOpen();
        T cached = memoryCache.get(key);
        if (cached != null) {
            observe(scope, key, cached, null, true);
            return cached;
        }

        long waitStarted = SourceInputObservation.ioStarted(scope);
        boolean loaded = false;
        try {
            CompletableFuture<T> future = getOrStartLoad(key);
            T tile = future.join();
            loaded = true;
            observe(scope, key, tile, null, false);
            return tile;
        } catch (CompletionException completionException) {
            Throwable cause = completionException.getCause();
            observe(scope, key, null, cause, false);
            if (cause instanceof RuntimeException runtimeException) {
                throw runtimeException;
            }
            throw new IllegalStateException("Failed to load tile " + key, cause);
        } finally {
            SourceInputObservation.ioFinished(scope, "sourceWait", waitStarted, 0, loaded);
        }
    }

    private void observe(
            SourceInputObservation.Observer scope,
            TileKey key,
            T value,
            Throwable failure,
            boolean memory) {
        if (scope == null || sourceDescriptor == null) {
            return;
        }
        while (failure instanceof CompletionException && failure.getCause() != null) {
            failure = failure.getCause();
        }
        CachedIdentity identity = sourceIdentities.get(key);
        // A newer reload must not supply the identity of an earlier waiter's value.
        if (identity != null && identity.value().get() != value) {
            identity = null;
        }
        if (failure != null) {
            scope.observe(
                    sourceDescriptor,
                    key,
                    null,
                    failure instanceof MissingTileException ? "missing" : "unavailable",
                    "request");
        } else {
            scope.observe(
                    sourceDescriptor,
                    key,
                    identity == null ? null : identity.identity(),
                    identity == null ? "identity-unavailable" : "decoded",
                    memory ? "memory" : identity == null ? "unknown" : identity.origin());
        }
    }

    private T decodeTracked(
            byte[] bytes, TileKey key, String origin, SourceInputObservation.Observer scope) {
        long started = SourceInputObservation.ioStarted(scope);
        boolean decoded = false;
        SourceInputObservation.Identity identity =
                sourceIdentities == null
                        ? null
                        : new SourceInputObservation.Identity(
                                SourceInputObservation.sha256(bytes), bytes.length);
        try {
            T tile = decoder.decode(bytes, key);
            decoded = true;
            if (identity != null) {
                sourceIdentities.put(
                        key, new CachedIdentity(identity, origin, new WeakReference<>(tile)));
            }
            return tile;
        } catch (RuntimeException failure) {
            if (scope != null && sourceDescriptor != null) {
                scope.observe(sourceDescriptor, key, identity, "decode-failed", origin);
            }
            throw failure;
        } finally {
            SourceInputObservation.ioFinished(scope, "decode", started, bytes.length, decoded);
        }
    }

    private record CachedIdentity(
            SourceInputObservation.Identity identity, String origin, WeakReference<?> value) {}

    private CompletableFuture<T> getOrStartLoad(TileKey key) {
        CompletableFuture<T> future;
        synchronized (lifecycleLock) {
            if (closed) {
                return CompletableFuture.failedFuture(closedException());
            }
            T cached = memoryCache.get(key);
            if (cached != null) {
                return CompletableFuture.completedFuture(cached);
            }
            future = new CompletableFuture<>();
            CompletableFuture<T> existing = inFlight.putIfAbsent(key, future);
            if (existing != null) {
                return existing;
            }
        }

        // Publish before scheduling: completion may run inline for an already
        // finished load and must never modify a map inside computeIfAbsent.
        try {
            SourceInputObservation.Observer scope = SourceInputObservation.current();
            CompletableFuture.supplyAsync(() -> loadTileBlocking(key, scope), executor)
                    .whenComplete((tile, failure) -> {
                        // Remove before waking waiters so a failed request can retry.
                        inFlight.remove(key, future);
                        if (failure == null) {
                            future.complete(tile);
                        } else {
                            future.completeExceptionally(failure);
                        }
                    });
        } catch (RuntimeException | Error failure) {
            // Scheduling itself can fail, e.g. when the executor is shutting down.
            inFlight.remove(key, future);
            future.completeExceptionally(failure);
        }
        return future;
    }

    void close() {
        List<CompletableFuture<T>> pending;
        synchronized (lifecycleLock) {
            if (closed) {
                return;
            }
            closed = true;
            pending = List.copyOf(inFlight.values());
            inFlight.clear();
        }
        // Complete outside the lock: consumer continuations may run inline.
        // In particular, queued tasks discarded by executor shutdown must not
        // leave the published load futures unfinished.
        for (CompletableFuture<T> future : pending) {
            future.completeExceptionally(closedException());
        }
    }

    private void requireOpen() {
        if (closed) {
            throw closedException();
        }
    }

    private static TileUnavailableException closedException() {
        return new TileUnavailableException("Tile service is closed");
    }

    private T loadTileBlocking(TileKey key, SourceInputObservation.Observer scope) {
        requireOpen();
        T memoryHit = memoryCache.get(key);
        if (memoryHit != null) {
            return memoryHit;
        }

        Path tilePath = tilePath(key);
        Path missingTilePath = missingTilePath(key);
        if (format == Format.PNG && Files.exists(missingTilePath)) {
            throw new MissingTileException(key, "Tile was previously marked missing");
        }
        T loaded;
        if (Files.exists(tilePath)) {
            loaded = tryLoadFromDisk(tilePath, key, scope);
            if (loaded == null) {
                deleteQuietly(tilePath);
                loaded = downloadAndPersistTile(key, tilePath, scope);
            }
        } else {
            loaded = downloadAndPersistTile(key, tilePath, scope);
        }

        requireOpen();
        memoryCache.put(key, loaded);
        return loaded;
    }

    private T tryLoadFromDisk(Path tilePath, TileKey key, SourceInputObservation.Observer scope) {
        try {
            byte[] bytes = readSource(tilePath, scope);
            return decodeTracked(bytes, key, "disk", scope);
        } catch (IOException | RuntimeException exception) {
            return null;
        }
    }

    private T downloadAndPersistTile(
            TileKey key, Path tilePath, SourceInputObservation.Observer scope) {
        try {
            byte[] bytes = fetchSource(key, scope);
            T tile;
            try {
                tile = decodeTracked(bytes, key, "network", scope);
            } catch (IllegalArgumentException | IllegalStateException exception) {
                throw new TileUnavailableException("Unable to decode tile " + key, exception);
            }
            long writeStarted = SourceInputObservation.ioStarted(scope);
            boolean persisted = false;
            try {
                persistTile(tilePath, bytes);
                persisted = true;
            } finally {
                SourceInputObservation.ioFinished(
                        scope, "cacheWrite", writeStarted, bytes.length, persisted);
            }
            if (format == Format.PNG) {
                deleteQuietly(missingTilePath(key));
            }
            return tile;
        } catch (HttpStatusException exception) {
            if (format == Format.PNG
                    && (exception.statusCode() == 404 || exception.statusCode() == 410)) {
                persistMissingTileMarker(key, exception);
                throw new MissingTileException(
                        key, "HTTP " + exception.statusCode() + " while fetching tile", exception);
            }
            throw new TileUnavailableException("Unable to fetch tile " + key, exception);
        } catch (IOException exception) {
            throw new TileUnavailableException("Unable to fetch tile " + key, exception);
        }
    }

    private byte[] readSource(Path path, SourceInputObservation.Observer scope) throws IOException {
        long started = SourceInputObservation.ioStarted(scope);
        byte[] bytes = null;
        try {
            bytes = Files.readAllBytes(path);
            return bytes;
        } finally {
            SourceInputObservation.ioFinished(
                    scope, "diskRead", started, bytes == null ? 0 : bytes.length, bytes != null);
        }
    }

    private byte[] fetchSource(TileKey key, SourceInputObservation.Observer scope)
            throws IOException {
        long started = SourceInputObservation.ioStarted(scope);
        byte[] bytes = null;
        try {
            bytes = downloader.fetch(key);
            return bytes;
        } finally {
            SourceInputObservation.ioFinished(
                    scope, "download", started, bytes == null ? 0 : bytes.length, bytes != null);
        }
    }

    private void persistTile(Path tilePath, byte[] bytes) throws IOException {
        Files.createDirectories(tilePath.getParent());
        Path tempFile = tilePath.resolveSibling(tilePath.getFileName() + ".part");
        Files.write(tempFile, bytes);
        try {
            Files.move(
                    tempFile,
                    tilePath,
                    StandardCopyOption.REPLACE_EXISTING,
                    StandardCopyOption.ATOMIC_MOVE);
        } catch (AtomicMoveNotSupportedException exception) {
            Files.move(tempFile, tilePath, StandardCopyOption.REPLACE_EXISTING);
        }
    }

    private void prefetchNeighbors(TileKey center) {
        if (closed || prefetchRadius <= 0) {
            return;
        }
        for (int dx = -prefetchRadius; dx <= prefetchRadius; dx++) {
            for (int dy = -prefetchRadius; dy <= prefetchRadius; dy++) {
                if (dx == 0 && dy == 0) {
                    continue;
                }
                TileKey neighbor = new TileKey(center.x() + dx, center.y() + dy);
                if (!tileValidator.isValid(neighbor)) {
                    continue;
                }
                enqueuePrefetch(neighbor);
            }
        }
    }

    private void enqueuePrefetch(TileKey key) {
        if (memoryCache.get(key) != null) {
            return;
        }
        getOrStartLoad(key);
    }

    private Path tilePath(TileKey key) {
        return diskCacheRoot.resolve(Integer.toString(key.x())).resolve(key.y() + format.suffix);
    }

    private Path missingTilePath(TileKey key) {
        return diskCacheRoot
                .resolve(Integer.toString(key.x()))
                .resolve(key.y() + ".png" + MISSING_TILE_SUFFIX);
    }

    private void persistMissingTileMarker(TileKey key, HttpStatusException exception) {
        Path markerPath = missingTilePath(key);
        try {
            Files.createDirectories(markerPath.getParent());
            String markerBody =
                    "status="
                            + exception.statusCode()
                            + System.lineSeparator()
                            + "uri="
                            + exception.uri()
                            + System.lineSeparator();
            Files.writeString(markerPath, markerBody);
        } catch (IOException markerWriteException) {
            LOGGER.debug(
                    "Unable to persist missing-tile marker for {}: {}",
                    key,
                    markerWriteException.toString());
        }
    }

    static boolean isValidEarthTile(TileKey key) {
        return isValidEarthTile(key, EarthGenConfig.activeZoom());
    }

    static boolean isValidEarthTile(TileKey key, int zoom) {
        int maxTile = EarthGenConfig.tileCountPerAxis(zoom);
        return key.x() >= 0 && key.x() < maxTile && key.y() >= 0 && key.y() < maxTile;
    }

    private static void deleteQuietly(Path path) {
        try {
            Files.deleteIfExists(path);
        } catch (IOException ignored) {
        }
    }

    long memoryCacheMaxWeightBytes() {
        return memoryCache.maxWeightBytes();
    }

    long currentMemoryCacheWeightBytes() {
        return memoryCache.currentWeightBytes();
    }

    void clearMemoryCache() {
        memoryCache.delegate.clear();
    }

    int memoryCacheTtlSeconds() {
        return memoryCache.ttlSeconds();
    }

    int prefetchRadius() {
        return prefetchRadius;
    }

    static ExecutorService createDefaultExecutor(int ioThreads) {
        int threads = Math.max(1, ioThreads);
        NamingCounter counter = new NamingCounter();
        ThreadFactory factory =
                runnable -> {
                    Thread thread = new Thread(runnable, "remote-png-tile-io-" + counter.next());
                    thread.setDaemon(true);
                    return thread;
                };
        return Executors.newFixedThreadPool(threads, factory);
    }

    interface TileDecoder<T> {
        T decode(byte[] bytes, TileKey key);
    }

    interface TileFetcher {
        byte[] fetch(TileKey key) throws IOException;
    }

    interface TileUrlBuilder {
        URI build(TileKey key);
    }

    interface TileValidator {
        boolean isValid(TileKey key);
    }

    record StoreConfig<T>(
            Path diskCacheRoot,
            ExecutorService executor,
            TileFetcher downloader,
            TileDecoder<T> decoder,
            TileValidator tileValidator,
            long memoryCacheMaxWeightBytes,
            int memoryCacheTtlSeconds,
            int prefetchRadius) {
        StoreConfig {
            Objects.requireNonNull(diskCacheRoot, "diskCacheRoot");
            Objects.requireNonNull(executor, "executor");
            Objects.requireNonNull(downloader, "downloader");
            Objects.requireNonNull(decoder, "decoder");
            Objects.requireNonNull(tileValidator, "tileValidator");
            memoryCacheMaxWeightBytes = Math.max(1L, memoryCacheMaxWeightBytes);
            memoryCacheTtlSeconds = Math.max(0, memoryCacheTtlSeconds);
            prefetchRadius = Math.max(0, prefetchRadius);
        }
    }

    record HttpFetchConfig(int maxFetchAttempts, Duration connectTimeout, Duration requestTimeout) {
        private static final HttpFetchConfig DEFAULT =
                new HttpFetchConfig(
                        DEFAULT_MAX_FETCH_ATTEMPTS,
                        DEFAULT_CONNECT_TIMEOUT,
                        DEFAULT_REQUEST_TIMEOUT);

        HttpFetchConfig {
            maxFetchAttempts = Math.max(1, maxFetchAttempts);
            Objects.requireNonNull(connectTimeout, "connectTimeout");
            Objects.requireNonNull(requestTimeout, "requestTimeout");
        }

        static HttpFetchConfig defaults() {
            return DEFAULT;
        }
    }

    static final class HttpTileFetcher implements TileFetcher {
        private final HttpClient client;
        private final TileUrlBuilder urlBuilder;
        private final int maxFetchAttempts;
        private final Duration requestTimeout;
        private final RetryWaiter retryWaiter;

        HttpTileFetcher(TileUrlBuilder urlBuilder, HttpFetchConfig config) {
            this(urlBuilder, config, TileRetryPolicy::awaitRetry);
        }

        HttpTileFetcher(
                TileUrlBuilder urlBuilder, HttpFetchConfig config, RetryWaiter retryWaiter) {
            this.urlBuilder = Objects.requireNonNull(urlBuilder);
            Objects.requireNonNull(config, "config");
            this.maxFetchAttempts = config.maxFetchAttempts();
            this.requestTimeout = config.requestTimeout();
            this.client = HttpClient.newBuilder().connectTimeout(config.connectTimeout()).build();
            this.retryWaiter = Objects.requireNonNull(retryWaiter);
        }

        @Override
        public byte[] fetch(TileKey key) throws IOException {
            SourceInputObservation.Observer scope = SourceInputObservation.current();
            URI uri = urlBuilder.build(key);
            IOException lastException = null;
            for (int attempt = 1; attempt <= maxFetchAttempts; attempt++) {
                if (Thread.currentThread().isInterrupted()) {
                    throw new IOException("Interrupted while requesting " + uri);
                }
                HttpRequest request =
                        HttpRequest.newBuilder(uri).GET().timeout(requestTimeout).build();
                try {
                    HttpResponse<byte[]> response;
                    long requestStarted = SourceInputObservation.ioStarted(scope);
                    byte[] responseBytes = null;
                    boolean successful = false;
                    try {
                        response = client.send(request, HttpResponse.BodyHandlers.ofByteArray());
                        responseBytes = response.body();
                        successful = response.statusCode() == 200;
                    } finally {
                        SourceInputObservation.ioFinished(
                                scope,
                                "httpRequest",
                                requestStarted,
                                responseBytes == null ? 0 : responseBytes.length,
                                successful);
                    }
                    if (response.statusCode() == 200) {
                        return response.body();
                    }
                    if (isNonRetriableStatus(response.statusCode())) {
                        throw new HttpStatusException(response.statusCode(), uri);
                    }
                    if (attempt == maxFetchAttempts) {
                        LOGGER.warn(
                                "[TX-WORLDGEN] tile fetch failed with status {} key={} attempt={} uri={}",
                                response.statusCode(),
                                key,
                                attempt,
                                uri);
                    }
                    lastException =
                            new IOException(
                                    "Unexpected HTTP status "
                                            + response.statusCode()
                                            + " for "
                                            + uri);
                } catch (InterruptedException exception) {
                    Thread.currentThread().interrupt();
                    throw new IOException("Interrupted while requesting " + uri, exception);
                } catch (HttpStatusException exception) {
                    LOGGER.debug(
                            "[TX-WORLDGEN] tile fetch returned non-retriable status {} key={} uri={}",
                            exception.statusCode(),
                            key,
                            uri);
                    throw exception;
                } catch (IOException exception) {
                    if (attempt == maxFetchAttempts) {
                        LOGGER.warn(
                                "[TX-WORLDGEN] tile fetch IOException key={} attempt={} uri={} error={}",
                                key,
                                attempt,
                                uri,
                                exception.toString());
                    }
                    lastException = exception;
                }
                if (attempt < maxFetchAttempts) {
                    long retryStarted = SourceInputObservation.ioStarted(scope);
                    boolean waited = false;
                    try {
                        retryWaiter.awaitRetry(attempt);
                        waited = true;
                    } catch (InterruptedException exception) {
                        Thread.currentThread().interrupt();
                        throw new IOException(
                                "Interrupted while backing off for " + uri, exception);
                    } finally {
                        SourceInputObservation.ioFinished(
                                scope, "retryWait", retryStarted, 0, waited);
                    }
                }
            }
            throw new IOException(
                    "Failed to fetch tile " + key + " after " + maxFetchAttempts + " attempts",
                    lastException);
        }

        private static boolean isNonRetriableStatus(int statusCode) {
            return statusCode >= 400 && statusCode < 500 && statusCode != 408 && statusCode != 429;
        }
    }

    @FunctionalInterface
    interface RetryWaiter {
        void awaitRetry(int failedAttempt) throws InterruptedException;
    }

    static final class HttpStatusException extends IOException {
        private final int statusCode;
        private final URI uri;

        HttpStatusException(int statusCode, URI uri) {
            super("Unexpected HTTP status " + statusCode + " for " + uri);
            this.statusCode = statusCode;
            this.uri = uri;
        }

        int statusCode() {
            return statusCode;
        }

        URI uri() {
            return uri;
        }
    }

    static final class MissingTileException extends TileUnavailableException {
        MissingTileException(TileKey key, String detail) {
            super("Known missing tile " + key + ": " + detail);
        }

        MissingTileException(TileKey key, String detail, Throwable cause) {
            super("Known missing tile " + key + ": " + detail, cause);
        }
    }

    private static final class MemoryWeightedCache<T extends WeightedCacheValue> {
        private final long maxWeightBytes;
        private final int ttlSeconds;
        private final WeightedAccessCache<TileKey, T> delegate;

        private MemoryWeightedCache(long maxWeightBytes, int ttlSeconds) {
            this.maxWeightBytes = Math.max(1L, maxWeightBytes);
            this.ttlSeconds = Math.max(0, ttlSeconds);
            this.delegate = new WeightedAccessCache<>(this.maxWeightBytes, this.ttlSeconds);
        }

        private T get(TileKey key) {
            return delegate.getIfPresent(key);
        }

        private void put(TileKey key, T value) {
            delegate.put(Objects.requireNonNull(key), Objects.requireNonNull(value));
        }

        private long maxWeightBytes() {
            return maxWeightBytes;
        }

        private int ttlSeconds() {
            return ttlSeconds;
        }

        private long currentWeightBytes() {
            return delegate.weightedSizeBytes();
        }
    }

    private static final class NamingCounter {
        private int value;

        synchronized int next() {
            value++;
            return value;
        }
    }
}
