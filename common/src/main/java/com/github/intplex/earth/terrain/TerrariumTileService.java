package com.github.intplex.earth.terrain;

import com.github.intplex.earth.EarthGenConfig;

import java.awt.image.BufferedImage;
import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.net.URI;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.HexFormat;
import java.util.Objects;
import java.util.concurrent.ExecutorService;

import javax.imageio.ImageIO;

public final class TerrariumTileService extends AbstractRasterTileService<TerrariumTile> {
    static final long APPROX_TILE_BYTES = EarthGenConfig.TILE_SIZE * EarthGenConfig.TILE_SIZE * 3L;
    static final long DEFAULT_MEMORY_CACHE_MAX_WEIGHT_BYTES =
            RemotePngTileStore.DEFAULT_MEMORY_CACHE_MAX_WEIGHT_BYTES;
    static final int DEFAULT_MEMORY_CACHE_TTL_SECONDS =
            TerrariumRuntimeConfig.DEFAULT_TILE_TTL_SECONDS;
    static final int PREFETCH_RADIUS =
            TerrariumRuntimeConfig.DEFAULT_TERRAIN_TILE_CONFIG.prefetchRadius();
    static final int DEFAULT_IO_THREADS = TerrariumRuntimeConfig.DEFAULT_SHARED_TILE_THREADS;
    static final String DEFAULT_BASE_URL =
            "https://elevation-tiles-prod.s3.amazonaws.com/terrarium";

    private final int zoom;

    public TerrariumTileService(Config config) {
        super(
                config.executor(),
                new RemotePngTileStore<>(
                        new RemotePngTileStore.StoreConfig<>(
                                config.diskCacheRoot(),
                                config.executor(),
                                config.downloader()::fetch,
                                TerrariumTileService::decodeTile,
                                key ->
                                        key.x() >= 0
                                                && key.x()
                                                        < TerrainSourceZoom.tileCount(config.zoom())
                                                && key.y() >= 0
                                                && key.y()
                                                        < TerrainSourceZoom.tileCount(
                                                                config.zoom()),
                                config.memoryCacheMaxWeightBytes(),
                                config.memoryCacheTtlSeconds(),
                                config.prefetchRadius()),
                        SourceInputObservation.descriptor(
                                "terrarium",
                                config.downloader().providerIdentity(),
                                config.zoom())),
                config.ownsExecutor());
        this.zoom = config.zoom();
    }

    static TerrariumTileService create(Path gameDir, int zoom) {
        return create(
                gameDir,
                zoom,
                DEFAULT_BASE_URL,
                TerrariumRuntimeConfig.DEFAULT_TERRAIN_TILE_CONFIG,
                DEFAULT_MEMORY_CACHE_MAX_WEIGHT_BYTES,
                DEFAULT_MEMORY_CACHE_TTL_SECONDS,
                createDefaultExecutor(DEFAULT_IO_THREADS),
                true);
    }

    static TerrariumTileService create(Path gameDir, int zoom, String baseUrl) {
        return create(
                gameDir,
                zoom,
                baseUrl,
                TerrariumRuntimeConfig.DEFAULT_TERRAIN_TILE_CONFIG,
                DEFAULT_MEMORY_CACHE_MAX_WEIGHT_BYTES,
                DEFAULT_MEMORY_CACHE_TTL_SECONDS,
                createDefaultExecutor(DEFAULT_IO_THREADS),
                true);
    }

    static TerrariumTileService create(
            Path gameDir,
            int zoom,
            String baseUrl,
            TerrariumRuntimeConfig.TileLayerConfig tileConfig,
            long memoryCacheMaxWeightBytes,
            int memoryCacheTtlSeconds,
            ExecutorService executor,
            boolean ownsExecutor) {
        int validatedZoom = TerrainSourceZoom.validate(zoom);
        return new TerrariumTileService(
                new Config(
                        gameDir.resolve(
                                Path.of(
                                        "cache",
                                        "terrarium_expanded",
                                        "terrarium",
                                        Integer.toString(validatedZoom))),
                        executor,
                        new HttpTileDownloader(baseUrl, validatedZoom),
                        memoryCacheMaxWeightBytes,
                        memoryCacheTtlSeconds,
                        tileConfig.prefetchRadius(),
                        validatedZoom,
                        ownsExecutor));
    }

    static TerrariumTileService forTesting(Config config) {
        return new TerrariumTileService(config);
    }

    protected static ExecutorService createDefaultExecutor() {
        return createDefaultExecutor(DEFAULT_IO_THREADS);
    }

    protected static ExecutorService createDefaultExecutor(int ioThreads) {
        return AbstractRasterTileService.createDefaultExecutor(ioThreads);
    }

    static long bytesForEntryCount(int entryCount) {
        return Math.max(1, entryCount) * APPROX_TILE_BYTES;
    }

    int zoom() {
        return zoom;
    }

    private static TerrariumTile decodeTile(byte[] bytes, TileKey key) {
        try (ByteArrayInputStream inputStream = new ByteArrayInputStream(bytes)) {
            BufferedImage image = ImageIO.read(inputStream);
            if (image == null) {
                throw new IllegalStateException(
                        "Terrarium tile " + key + " was not a valid PNG image");
            }
            String sourceHash = null;
            if (TerrainSampleProvenance.enabled() || SourceInputObservation.enabled()) {
                sourceHash =
                        HexFormat.of()
                                .formatHex(MessageDigest.getInstance("SHA-256").digest(bytes));
            }
            return new TerrariumTile(key, image, sourceHash);
        } catch (IOException exception) {
            throw new IllegalStateException("Unable to decode tile " + key, exception);
        } catch (NoSuchAlgorithmException impossible) {
            throw new IllegalStateException("SHA-256 is unavailable", impossible);
        }
    }

    static URI buildTileUri(TileKey key, int zoom) {
        return buildTileUri(DEFAULT_BASE_URL, key, zoom);
    }

    static URI buildTileUri(String baseUrl, TileKey key, int zoom) {
        int validatedZoom = TerrainSourceZoom.validate(zoom);
        String normalizedBaseUrl = normalizeBaseUrl(baseUrl);
        return URI.create(
                normalizedBaseUrl + "/" + validatedZoom + "/" + key.x() + "/" + key.y() + ".png");
    }

    private static String normalizeBaseUrl(String baseUrl) {
        String trimmed = Objects.requireNonNull(baseUrl, "baseUrl").trim();
        if (trimmed.isEmpty()) {
            throw new IllegalArgumentException("baseUrl must not be blank");
        }
        if (trimmed.endsWith("/")) {
            return trimmed.substring(0, trimmed.length() - 1);
        }
        return trimmed;
    }

    record Config(
            Path diskCacheRoot,
            ExecutorService executor,
            TileDownloader downloader,
            long memoryCacheMaxWeightBytes,
            int memoryCacheTtlSeconds,
            int prefetchRadius,
            int zoom,
            boolean ownsExecutor) {
        Config {
            Objects.requireNonNull(diskCacheRoot, "diskCacheRoot");
            Objects.requireNonNull(executor, "executor");
            Objects.requireNonNull(downloader, "downloader");
            memoryCacheMaxWeightBytes = Math.max(1L, memoryCacheMaxWeightBytes);
            memoryCacheTtlSeconds = Math.max(0, memoryCacheTtlSeconds);
            prefetchRadius = Math.max(0, prefetchRadius);
            zoom = TerrainSourceZoom.validate(zoom);
        }

        Config(
                Path diskCacheRoot,
                ExecutorService executor,
                TileDownloader downloader,
                int memoryCacheEntries,
                int prefetchRadius,
                int zoom) {
            this(
                    diskCacheRoot,
                    executor,
                    downloader,
                    bytesForEntryCount(memoryCacheEntries),
                    DEFAULT_MEMORY_CACHE_TTL_SECONDS,
                    prefetchRadius,
                    zoom,
                    true);
        }

        Config(
                Path diskCacheRoot,
                ExecutorService executor,
                TileDownloader downloader,
                int memoryCacheEntries,
                int memoryCacheTtlSeconds,
                int prefetchRadius,
                int zoom) {
            this(
                    diskCacheRoot,
                    executor,
                    downloader,
                    bytesForEntryCount(memoryCacheEntries),
                    memoryCacheTtlSeconds,
                    prefetchRadius,
                    zoom,
                    true);
        }
    }

    interface TileDownloader {
        byte[] fetch(TileKey key) throws IOException;

        default String providerIdentity() {
            return "unavailable";
        }
    }

    static final class HttpTileDownloader implements TileDownloader {
        private final RemotePngTileStore.HttpTileFetcher fetcher;
        private final String provider;

        HttpTileDownloader(int zoom) {
            this(DEFAULT_BASE_URL, zoom);
        }

        HttpTileDownloader(String baseUrl, int zoom) {
            int validatedZoom = TerrainSourceZoom.validate(zoom);
            String normalizedBaseUrl = normalizeBaseUrl(baseUrl);
            this.provider = normalizedBaseUrl;
            this.fetcher =
                    new RemotePngTileStore.HttpTileFetcher(
                            key -> buildTileUri(normalizedBaseUrl, key, validatedZoom),
                            RemotePngTileStore.HttpFetchConfig.defaults());
        }

        @Override
        public byte[] fetch(TileKey key) throws IOException {
            return fetcher.fetch(key);
        }

        @Override
        public String providerIdentity() {
            return provider;
        }
    }
}
