package com.github.intplex.earth.terrain;

import com.github.intplex.earth.EarthGenConfig;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import java.awt.image.BufferedImage;
import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.net.URI;
import java.nio.file.Path;
import java.util.Objects;
import java.util.concurrent.ExecutorService;

import javax.imageio.ImageIO;

public final class EcoregionTileService extends AbstractRasterTileService<EcoregionTile> {
    private static final Logger LOGGER = LoggerFactory.getLogger("terrarium_expanded.worldgen");
    static final long APPROX_TILE_BYTES =
            EarthGenConfig.ECOREGION_REDUCED_TILE_SIZE
                    * EarthGenConfig.ECOREGION_REDUCED_TILE_SIZE
                    * 2L;
    static final long DEFAULT_MEMORY_CACHE_MAX_WEIGHT_BYTES =
            RemotePngTileStore.DEFAULT_MEMORY_CACHE_MAX_WEIGHT_BYTES / 2L;
    static final int DEFAULT_MEMORY_CACHE_TTL_SECONDS =
            TerrariumRuntimeConfig.DEFAULT_TILE_TTL_SECONDS;
    static final int PREFETCH_RADIUS =
            TerrariumRuntimeConfig.DEFAULT_ECOREGION_TILE_CONFIG.prefetchRadius();
    static final int DEFAULT_IO_THREADS = TerrariumRuntimeConfig.DEFAULT_SHARED_TILE_THREADS;
    static final String DEFAULT_BASE_URL = EarthGenerationProfile.DEFAULT_BIOMES_BASE_URL;

    public EcoregionTileService(Config config) {
        super(
                config.executor(),
                new RemotePngTileStore<>(
                        new RemotePngTileStore.StoreConfig<>(
                                config.diskCacheRoot(),
                                config.executor(),
                                config.downloader()::fetch,
                                EcoregionTileService::decodeTile,
                                EcoregionTileService::isValidReducedTileKey,
                                config.memoryCacheMaxWeightBytes(),
                                config.memoryCacheTtlSeconds(),
                                config.prefetchRadius()),
                        SourceInputObservation.descriptor(
                                "ecoregions",
                                config.downloader().providerIdentity(),
                                EarthGenConfig.ECOREGION_SOURCE_ZOOM)),
                config.ownsExecutor());
    }

    static EcoregionTileService create(Path gameDir) {
        return create(
                gameDir,
                DEFAULT_BASE_URL,
                TerrariumRuntimeConfig.DEFAULT_ECOREGION_TILE_CONFIG,
                DEFAULT_MEMORY_CACHE_MAX_WEIGHT_BYTES,
                DEFAULT_MEMORY_CACHE_TTL_SECONDS,
                createDefaultExecutor(DEFAULT_IO_THREADS),
                true);
    }

    static EcoregionTileService create(Path gameDir, String baseUrl) {
        return create(
                gameDir,
                baseUrl,
                TerrariumRuntimeConfig.DEFAULT_ECOREGION_TILE_CONFIG,
                DEFAULT_MEMORY_CACHE_MAX_WEIGHT_BYTES,
                DEFAULT_MEMORY_CACHE_TTL_SECONDS,
                createDefaultExecutor(DEFAULT_IO_THREADS),
                true);
    }

    static EcoregionTileService create(
            Path gameDir,
            String baseUrl,
            TerrariumRuntimeConfig.TileLayerConfig tileConfig,
            long memoryCacheMaxWeightBytes,
            int memoryCacheTtlSeconds,
            ExecutorService executor,
            boolean ownsExecutor) {
        return new EcoregionTileService(
                new Config(
                        gameDir.resolve(
                                Path.of(
                                        "cache",
                                        "terrarium_expanded",
                                        "ecoregions",
                                        Integer.toString(EarthGenConfig.ECOREGION_SOURCE_ZOOM))),
                        executor,
                        new HttpTileDownloader(baseUrl),
                        memoryCacheMaxWeightBytes,
                        memoryCacheTtlSeconds,
                        tileConfig.prefetchRadius(),
                        ownsExecutor));
    }

    static EcoregionTileService forTesting(Config config) {
        return new EcoregionTileService(config);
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

    private static EcoregionTile decodeTile(byte[] bytes, TileKey key) {
        try (ByteArrayInputStream inputStream = new ByteArrayInputStream(bytes)) {
            BufferedImage image = ImageIO.read(inputStream);
            if (image == null) {
                throw new IllegalStateException(
                        "Ecoregion tile " + key + " was not a valid PNG image");
            }
            return new EcoregionTile(key, image);
        } catch (IOException exception) {
            throw new IllegalStateException("Unable to decode ecoregion tile " + key, exception);
        }
    }

    static boolean isValidReducedTileKey(TileKey key) {
        int maxTile = EarthGenConfig.ECOREGION_REDUCED_TILE_COUNT_PER_AXIS;
        return key.x() >= 0 && key.x() < maxTile && key.y() >= 0 && key.y() < maxTile;
    }

    static URI buildTileUri(TileKey key) {
        return buildTileUri(DEFAULT_BASE_URL, key);
    }

    static URI buildTileUri(String baseUrl, TileKey key) {
        String normalizedBaseUrl = normalizeBaseUrl(baseUrl);
        return URI.create(
                normalizedBaseUrl
                        + "/"
                        + EarthGenConfig.ECOREGION_SOURCE_ZOOM
                        + "/"
                        + key.x()
                        + "/"
                        + key.y()
                        + ".png");
    }

    static String normalizeBaseUrl(String baseUrl) {
        String trimmed = Objects.requireNonNull(baseUrl, "baseUrl").trim();
        if (trimmed.isEmpty()) {
            throw new IllegalArgumentException("baseUrl must not be blank");
        }
        while (trimmed.endsWith("/")) {
            trimmed = trimmed.substring(0, trimmed.length() - 1);
        }
        if (trimmed.isEmpty()) {
            throw new IllegalArgumentException("baseUrl must not be blank");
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
            boolean ownsExecutor) {
        Config {
            Objects.requireNonNull(diskCacheRoot, "diskCacheRoot");
            Objects.requireNonNull(executor, "executor");
            Objects.requireNonNull(downloader, "downloader");
            memoryCacheMaxWeightBytes = Math.max(1L, memoryCacheMaxWeightBytes);
            memoryCacheTtlSeconds = Math.max(0, memoryCacheTtlSeconds);
            prefetchRadius = Math.max(0, prefetchRadius);
        }

        Config(
                Path diskCacheRoot,
                ExecutorService executor,
                TileDownloader downloader,
                int memoryCacheEntries,
                int prefetchRadius) {
            this(
                    diskCacheRoot,
                    executor,
                    downloader,
                    bytesForEntryCount(memoryCacheEntries),
                    DEFAULT_MEMORY_CACHE_TTL_SECONDS,
                    prefetchRadius,
                    true);
        }

        Config(
                Path diskCacheRoot,
                ExecutorService executor,
                TileDownloader downloader,
                int memoryCacheEntries,
                int memoryCacheTtlSeconds,
                int prefetchRadius) {
            this(
                    diskCacheRoot,
                    executor,
                    downloader,
                    bytesForEntryCount(memoryCacheEntries),
                    memoryCacheTtlSeconds,
                    prefetchRadius,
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

        HttpTileDownloader() {
            this(DEFAULT_BASE_URL);
        }

        HttpTileDownloader(String baseUrl) {
            String normalizedBaseUrl = normalizeBaseUrl(baseUrl);
            this.provider = normalizedBaseUrl;
            LOGGER.info(
                    "[TX-BIOME] reduced ecoregion tile URL set to {}/{} (tile_size={} request_grid={}x{})",
                    normalizedBaseUrl,
                    EarthGenConfig.ECOREGION_SOURCE_ZOOM,
                    EarthGenConfig.ECOREGION_REDUCED_TILE_SIZE,
                    EarthGenConfig.ECOREGION_REDUCED_TILE_COUNT_PER_AXIS,
                    EarthGenConfig.ECOREGION_REDUCED_TILE_COUNT_PER_AXIS);
            this.fetcher =
                    new RemotePngTileStore.HttpTileFetcher(
                            key -> EcoregionTileService.buildTileUri(normalizedBaseUrl, key),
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
