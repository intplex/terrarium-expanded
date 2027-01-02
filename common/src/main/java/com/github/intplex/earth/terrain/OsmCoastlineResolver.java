package com.github.intplex.earth.terrain;

import com.github.intplex.earth.EarthGenConfig;

import java.io.ByteArrayInputStream;
import java.io.DataInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.util.UUID;
import java.util.concurrent.ExecutorService;
import java.util.zip.GZIPInputStream;

/**
 * Resolves selected regions using OSM coastlines, separate depth and finer land elevation sources.
 */
final class OsmCoastlineResolver implements AutoCloseable {
    // The mask grid is independent of the configurable Terrarium depth zoom.
    private static final int MASK_ZOOM = 12;
    private static final int REGION_SHIFT = 14; // One XYZ z6 region is 16384 x 16384 mask pixels.
    private static final int REGION_SIZE = 1 << REGION_SHIFT;
    private static final int PATCH_SIZE = 64;
    private static final int PATCHES = REGION_SIZE / PATCH_SIZE;
    private static final int PATCH_BYTES = PATCH_SIZE * PATCH_SIZE / 8;
    private static final int MAGIC = 0x54584331; // TXC1
    private final RemotePngTileStore<Region> regions;

    OsmCoastlineResolver(
            Path gameDir,
            String baseUrl,
            ExecutorService executor,
            long budgetBytes,
            int ttlSeconds) {
        String root = normalizeBaseUrl(baseUrl);
        var fetcher =
                new RemotePngTileStore.HttpTileFetcher(
                        key -> URI.create(root + "/6/" + key.x() + "/" + key.y() + ".bin.gz"),
                        RemotePngTileStore.HttpFetchConfig.defaults());
        regions =
                new RemotePngTileStore<>(
                        new RemotePngTileStore.StoreConfig<>(
                                cacheRoot(gameDir, root),
                                executor,
                                fetcher,
                                OsmCoastlineResolver::decodeTile,
                                key -> key.x() >= 0 && key.x() < 64 && key.y() >= 0 && key.y() < 64,
                                budgetBytes,
                                ttlSeconds,
                                0),
                        RemotePngTileStore.Format.COASTLINE,
                        SourceInputObservation.descriptor("osm-coastline-mask", root, 6));
    }

    static String normalizeBaseUrl(String value) {
        URI uri = URI.create(value.strip());
        if (uri.getHost() == null
                || uri.getQuery() != null
                || uri.getFragment() != null
                || uri.getUserInfo() != null
                || !("https".equalsIgnoreCase(uri.getScheme())
                        || "http".equalsIgnoreCase(uri.getScheme()))) {
            throw new IllegalArgumentException(
                    "Expected an HTTP(S) coastline base URL without credentials, query or fragment");
        }
        return uri.toASCIIString().replaceFirst("/+$", "");
    }

    static Path cacheRoot(Path gameDir, String root) {
        // Each source has its own cache so switching mirrors cannot reuse stale masks.
        String namespace = UUID.nameUUIDFromBytes(root.getBytes(StandardCharsets.UTF_8)).toString();
        return gameDir.resolve(Path.of("cache", "terrarium_expanded", "coastline", namespace, "6"));
    }

    private static Region decodeTile(byte[] bytes, TileKey key) {
        try {
            return decode(new ByteArrayInputStream(bytes), key);
        } catch (IOException exception) {
            throw new TileUnavailableException("Invalid OSM coastline mask " + key, exception);
        }
    }

    record Resolution(boolean ocean, double meters) {
        int terrainY(EarthGenerationProfile profile) {
            int mapped = EarthGenConfig.mapMetersToTerrainY(meters);
            if (!ocean) {
                return mapped;
            }
            // Leave at least one block of water in a narrow channel if the configured floor permits
            // it.
            int shallowBed = Math.max(profile.oceanFloorY(), profile.seaLevel() - 2);
            return Math.min(mapped, shallowBed);
        }
    }

    Resolution resolve(
            int blockX,
            int blockZ,
            int zoom,
            int sourceZoom,
            double primary,
            OceanBathymetryRecovery.SourceZoomMetersSampler sampler,
            LandElevationBoundary.PrimarySampler primarySampler,
            TerrainSampleProvenance.Builder trace) {
        if (!isOcean(blockX, blockZ, zoom)) {
            if (trace != null) {
                trace.configured =
                        new TerrainSampleProvenance.RecoveryDecision(
                                "osm-land", null, Math.max(0.0, primary));
            }
            if (primary > 0.0 && Double.isFinite(primary)) {
                return new Resolution(false, primary);
            }
            double land =
                    LandElevationRecovery.recoverMeters(
                            blockX,
                            blockZ,
                            zoom,
                            primary,
                            sampler,
                            (x, z) ->
                                    BadTerrainTileRegistry.coastlineSourceZoomFor(zoom, x, z)
                                                            .isEmpty()
                                                    || isOcean(x, z, zoom)
                                            ? null
                                            : primarySampler.sampleMeters(x, z),
                            trace == null
                                    ? null
                                    : new LandElevationRecovery.RecoveryObserver() {
                                        @Override
                                        public void recovered(int landZoom, double meters) {
                                            trace.configured =
                                                    new TerrainSampleProvenance.RecoveryDecision(
                                                            "osm-land-elevation", landZoom, meters);
                                        }

                                        @Override
                                        public void conditioned(int landZoom, double meters) {
                                            trace.configured =
                                                    new TerrainSampleProvenance.RecoveryDecision(
                                                            "osm-land-elevation-seam",
                                                            landZoom,
                                                            meters);
                                        }

                                        @Override
                                        public void gapRecovered(int landZoom, double meters) {
                                            trace.configured =
                                                    new TerrainSampleProvenance.RecoveryDecision(
                                                            "osm-land-elevation-gap",
                                                            landZoom,
                                                            meters);
                                        }
                                    });
            return new Resolution(false, land);
        }
        // Offshore noise spans both signs around zero. Keep a primary bed that already
        // provides more than the minimum one-block water column.
        if (primary < 0.0
                && EarthGenConfig.mapMetersToTerrainY(primary)
                        < EarthGenConfig.activeSeaLevel() - 2) {
            if (trace != null) {
                trace.configured =
                        new TerrainSampleProvenance.RecoveryDecision(
                                "osm-primary-depth", sourceZoom, primary);
            }
            return new Resolution(true, primary);
        }

        // A mountainous corner must not cancel neighbouring depth. Give land corners zero depth,
        // retaining their interpolation weights so a coarse shoreline tapers toward shallow water.
        double depth =
                OceanBathymetryRecovery.sampleBilinearMeters(
                                blockX,
                                blockZ,
                                zoom,
                                sourceZoom,
                                (key, x, y) -> {
                                    Double meters = sampler.sampleMeters(sourceZoom, key, x, y);
                                    return meters == null ? null : Math.min(0.0, meters);
                                },
                                OceanBathymetryRecovery.InterpolationClamp.OCEAN_ONLY)
                        .orElseThrow(() ->
                                new TileUnavailableException(
                                        "Required Terrarium depth unavailable at zoom "
                                                + sourceZoom));
        // A valid all-land/zero coarse footprint can miss a narrow channel entirely.
        double meters = depth < 0.0 ? depth : Math.min(0.0, primary);
        if (trace != null) {
            String reason =
                    depth < 0.0
                            ? "osm-depth"
                            : (meters < 0.0 ? "osm-primary-depth" : "osm-shallow");
            trace.configured =
                    new TerrainSampleProvenance.RecoveryDecision(reason, sourceZoom, meters);
        }
        return new Resolution(true, meters);
    }

    boolean isOcean(int blockX, int blockZ, int zoom) {
        int shift = MASK_ZOOM - zoom;
        int half = EarthGenConfig.halfSpanForZoom(zoom);
        int x = (blockX + half) << shift;
        int y = (blockZ + half) << shift;
        TileKey key = new TileKey(x >> REGION_SHIFT, y >> REGION_SHIFT);
        Region region = regions.requireTile(key);
        return !region.land(x & (REGION_SIZE - 1), y & (REGION_SIZE - 1));
    }

    static Region decode(InputStream stream, TileKey key) throws IOException {
        // Compressed bytes are already in memory. Larger reads reduce inflater calls on complex
        // coasts.
        try (DataInputStream input = new DataInputStream(new GZIPInputStream(stream, 16 * 1024))) {
            if (input.readInt() != MAGIC
                    || input.readUnsignedByte() != key.x()
                    || input.readUnsignedByte() != key.y()) {
                throw new IOException("Unexpected coastline format or region " + key);
            }
            byte[] flags = new byte[PATCHES * PATCHES];
            input.readFully(flags);
            int[] offsets = new int[flags.length];
            int bytes = 0;
            for (int i = 0; i < flags.length; i++) {
                switch (flags[i]) {
                    case 0 -> offsets[i] = Region.SEA;
                    case 1 -> offsets[i] = Region.LAND;
                    case 2 -> {
                        offsets[i] = bytes;
                        bytes += PATCH_BYTES;
                    }
                    default -> throw new IOException("Invalid coastline patch type");
                }
            }
            byte[] bits = new byte[bytes];
            input.readFully(bits);
            if (input.read() != -1) {
                throw new IOException("Trailing coastline data");
            }
            return new Region(offsets, bits);
        }
    }

    record Region(int[] offsets, byte[] bits) implements WeightedCacheValue {
        private static final int SEA = -1;
        private static final int LAND = -2;

        boolean land(int x, int y) {
            int offset = offsets[y / PATCH_SIZE * PATCHES + x / PATCH_SIZE];
            if (offset < 0) {
                return offset == LAND;
            }
            int bit = (y % PATCH_SIZE) * PATCH_SIZE + x % PATCH_SIZE;
            return (bits[offset + bit / 8] & (0x80 >> (bit % 8))) != 0;
        }

        @Override
        public int estimatedBytes() {
            return offsets.length * Integer.BYTES + bits.length;
        }
    }

    long maxWeightBytes() {
        return regions.memoryCacheMaxWeightBytes();
    }

    long weightBytes() {
        return regions.currentMemoryCacheWeightBytes();
    }

    void clear() {
        regions.clearMemoryCache();
    }

    @Override
    public void close() {
        regions.close();
    }
}
