package com.github.intplex.earth.terrain;

import com.github.intplex.earth.EarthGenConfig;

import net.minecraft.world.level.levelgen.DensityFunction;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import java.util.Locale;
import java.util.Objects;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.locks.ReentrantLock;
import java.util.function.BiFunction;

public final class TerrainService {
    private static final Logger LOGGER = LoggerFactory.getLogger("terrarium_expanded.worldgen");
    static final int CHUNK_WIDTH = 16;
    static final int OUT_OF_BOUNDS_SOLID_TOP_Y = EarthGenConfig.MIN_Y - 1;
    private static volatile CaveBiomeDepthProfile caveBiomeDepthProfile =
            CaveBiomeDepthProfile.VANILLA_FALLBACK;

    private TerrainService() {}

    public static double continentalnessAtXZ(DensityFunction.FunctionContext functionContext) {
        return snapshotFor(functionContext.blockX(), functionContext.blockZ())
                .resolveContinentalness(functionContext.blockX(), functionContext.blockZ());
    }

    public static double depthDensityAtY(DensityFunction.FunctionContext functionContext) {
        int solidTopY =
                snapshotFor(functionContext.blockX(), functionContext.blockZ())
                        .effectiveSolidTopY(functionContext.blockX(), functionContext.blockZ());
        return biomeDepthAtY(functionContext.blockY(), solidTopY);
    }

    public static void syncCaveBiomeDepthProfile(CaveBiomeDepthProfile profile) {
        caveBiomeDepthProfile =
                Objects.requireNonNullElse(profile, CaveBiomeDepthProfile.VANILLA_FALLBACK);
    }

    public static double envelopeDensityAtXYZ(DensityFunction.FunctionContext functionContext) {
        int solidTopY =
                snapshotFor(functionContext.blockX(), functionContext.blockZ())
                        .effectiveSolidTopY(functionContext.blockX(), functionContext.blockZ());
        return functionContext.blockY() <= solidTopY ? 1.0 : -1.0;
    }

    public static double envelopDensityAtXYZ(DensityFunction.FunctionContext functionContext) {
        return envelopeDensityAtXYZ(functionContext);
    }

    public static int terrainYAtXZ(int blockX, int blockZ) {
        int resolvedY = snapshotFor(blockX, blockZ).terrainY(blockX, blockZ);
        return resolvedY == OUT_OF_BOUNDS_SOLID_TOP_Y ? EarthGenConfig.MIN_TERRAIN_Y : resolvedY;
    }

    public static int effectiveSolidTopYAtXZ(int blockX, int blockZ) {
        int resolvedY = snapshotFor(blockX, blockZ).effectiveSolidTopY(blockX, blockZ);
        return resolvedY == OUT_OF_BOUNDS_SOLID_TOP_Y ? EarthGenConfig.MIN_TERRAIN_Y : resolvedY;
    }

    /** Source ocean classification, before artificial inland beds lower terrain. */
    public static boolean isOceanAtXZ(int blockX, int blockZ) {
        return snapshotFor(blockX, blockZ).oceanAt(blockX, blockZ);
    }

    /**
     * Source-supported interiors, including certified complete-lake cores when infill is enabled.
     */
    public static boolean isInlandWaterInteriorAtXZ(int blockX, int blockZ) {
        return snapshotFor(blockX, blockZ).inlandWaterInteriorAt(blockX, blockZ);
    }

    public static int inlandWaterSurfaceYAtXZ(int blockX, int blockZ) {
        return snapshotFor(blockX, blockZ).inlandWaterSurfaceY(blockX, blockZ);
    }

    public static WaterBodyKind inlandWaterKindAtXZ(int blockX, int blockZ) {
        return snapshotFor(blockX, blockZ).waterBodyKind(blockX, blockZ);
    }

    /** Internal surface sampling boundary. Acquire once per touched 16 by 16 area. */
    public static TerrainChunkView chunkViewAt(int blockX, int blockZ) {
        return snapshotFor(blockX, blockZ);
    }

    public static boolean inlandWaterEnabled() {
        return TerrainServices.requireContext()
                .terrainRuntimeState()
                .inlandWaterSettings()
                .enabled();
    }

    public static boolean waterInfillEnabled() {
        InlandWaterSettings settings =
                TerrainServices.requireContext().terrainRuntimeState().inlandWaterSettings();
        return settings.enabled() && settings.waterInfill();
    }

    /** Raw mapped-water support for restoring one missing bed voxel after CARVERS. */
    public static boolean hasRawShallowWaterSupportAtXZ(
            int blockX, int blockZ, int mappedWaterSurfaceY) {
        EarthRuntimeContext context = TerrainServices.requireContext();
        InlandWaterSettings settings = context.terrainRuntimeState().inlandWaterSettings();
        if (!settings.enabled() || !settings.waterInfill()) {
            return false;
        }
        // This is queried only after snapshot construction has finished. Reuse
        // tile caches, never a refined snapshot or neighboring CARVERS blocks.
        EarthSamplingFacade.LocalTileCaches tileCaches = EarthSamplingFacade.chunkLocalCaches();
        return hasRawShallowWaterSupport(
                blockX,
                blockZ,
                mappedWaterSurfaceY,
                settings,
                (x, z) -> EarthSamplingFacade.sampleTerrain(context, x, z, tileCaches));
    }

    static boolean hasRawShallowWaterSupport(
            int blockX,
            int blockZ,
            int mappedWaterSurfaceY,
            InlandWaterSettings settings,
            BiFunction<Integer, Integer, EarthSamplingResult.TerrainProbe> rawSampler) {
        if (!settings.enabled() || !settings.waterInfill()) {
            return false;
        }
        if (!isKnownRawWaterAtHead(rawSampler.apply(blockX, blockZ), mappedWaterSurfaceY)) {
            return false;
        }
        // At most five original source probes, independent of how much of the
        // surrounding water band survived carving. No component is expanded.
        boolean opposedXPeersMatch =
                isKnownRawWaterAtHead(rawSampler.apply(blockX - 1, blockZ), mappedWaterSurfaceY)
                        && isKnownRawWaterAtHead(
                                rawSampler.apply(blockX + 1, blockZ), mappedWaterSurfaceY);
        if (opposedXPeersMatch) {
            return true;
        }
        boolean opposedZPeersMatch =
                isKnownRawWaterAtHead(rawSampler.apply(blockX, blockZ - 1), mappedWaterSurfaceY)
                        && isKnownRawWaterAtHead(
                                rawSampler.apply(blockX, blockZ + 1), mappedWaterSurfaceY);
        return opposedZPeersMatch;
    }

    private static boolean isKnownRawWaterAtHead(
            EarthSamplingResult.TerrainProbe probe, int mappedWaterSurfaceY) {
        boolean knownSourceData =
                probe.inBounds()
                        && probe.surfaceWaterDataAvailable()
                        && probe.surfaceWaterPixelKnown();
        if (!knownSourceData) {
            return false;
        }
        boolean inlandRawWater = probe.rawSurfaceWater() && !probe.ocean();
        return inlandRawWater && probe.terrainY() == mappedWaterSurfaceY;
    }

    public static double erosionAtXZ(DensityFunction.FunctionContext functionContext) {
        return snapshotFor(functionContext.blockX(), functionContext.blockZ())
                .resolveErosion(functionContext.blockX(), functionContext.blockZ());
    }

    public static double weirdnessAtXZ(DensityFunction.FunctionContext functionContext) {
        return snapshotFor(functionContext.blockX(), functionContext.blockZ())
                .resolveWeirdness(functionContext.blockX(), functionContext.blockZ());
    }

    public static void clearCaches() {
        EarthRuntimeContext context = TerrainServices.requireContext();
        context.clearCaches();
        WorldgenPlayerDiagnostics.clear();
    }

    static double depthFromTerrainY(int terrainY) {
        int seaLevel = EarthGenConfig.activeSeaLevel();
        if (terrainY >= seaLevel) {
            return clamp(
                    (terrainY - seaLevel)
                            / (double) Math.max(1, EarthGenConfig.activeMaxTerrainY() - seaLevel));
        }
        return clamp(
                (terrainY - seaLevel)
                        / (double) Math.max(1, seaLevel - EarthGenConfig.MIN_TERRAIN_Y));
    }

    public static double biomeDepthAtY(int blockY, int solidTopY) {
        return caveBiomeDepthProfile.sampleDepth(blockY, solidTopY);
    }

    public static boolean isUndergroundBiomeDepth(int blockY, int solidTopY) {
        return caveBiomeDepthProfile.isUndergroundBiomeDepth(blockY, solidTopY);
    }

    static RuntimeState newRuntimeState(
            TerrariumRuntimeConfig runtimeConfig, InlandWaterSettings inlandWater) {
        TerrariumRuntimeConfig.SamplingConfig samplingConfig = runtimeConfig.sampling();
        long lakeBudgetBytes =
                Math.max(1L, Math.min(1_048_576L, runtimeConfig.snapshotBudgetBytes() / 16L));
        return new RuntimeState(
                inlandWater,
                SurfaceWaterCoverageSettings.DEFAULT,
                new BoundedDedupeSet<>(8192),
                new BoundedDedupeSet<>(8192),
                new BoundedDedupeSet<>(8192),
                new BoundedDedupeSet<>(8192),
                new BoundedDedupeSet<>(8192),
                ThreadLocal.withInitial(HotSnapshotCache::new),
                new ChunkSnapshotCache(
                        runtimeConfig.snapshotBudgetBytes() - lakeBudgetBytes,
                        runtimeConfig.snapshotTtlSeconds()),
                new InlandLakeResolver(lakeBudgetBytes, runtimeConfig.snapshotTtlSeconds()),
                samplingConfig.chunkLocalCacheEntries(),
                samplingConfig.biomeLocalCacheEntries(),
                samplingConfig.threadLocalIdleSeconds());
    }

    static String sampleContextLabel(TileKey tileKey, int blockX, int blockZ) {
        return "tile="
                + tileKey
                + " blockX="
                + blockX
                + " blockZ="
                + blockZ
                + " chunkX="
                + Math.floorDiv(blockX, CHUNK_WIDTH)
                + " chunkZ="
                + Math.floorDiv(blockZ, CHUNK_WIDTH)
                + " geo="
                + geoDebugString(blockX, blockZ)
                + " "
                + WorldgenPlayerDiagnostics.currentPlayerLabel();
    }

    static void logWarn(String message, Object arg1, Object arg2) {
        LOGGER.warn(message, arg1, arg2);
    }

    static void logWarn(String message, Object arg1, Object arg2, Object arg3) {
        LOGGER.warn(message, arg1, arg2, arg3);
    }

    private static TerrainChunkSnapshot snapshotFor(int blockX, int blockZ) {
        EarthRuntimeContext context = TerrainServices.requireContext();
        RuntimeState runtimeState = context.terrainRuntimeState();
        HotSnapshotCache hotCache = runtimeState.hotSnapshots().get();
        TerrainChunkSnapshot hot = hotCache.get(blockX, blockZ);
        if (hot != null) {
            return hot;
        }
        TerrainChunkSnapshot loaded =
                runtimeState
                        .snapshotCache()
                        .getOrBuildFor(
                                blockX,
                                blockZ,
                                (chunkMinX, chunkMinZ) ->
                                        TerrainChunkSnapshotBuilder.build(
                                                chunkMinX, chunkMinZ, runtimeState, context));
        hotCache.put(loaded);
        return loaded;
    }

    static Object snapshotIdentityForTesting(int blockX, int blockZ) {
        return snapshotFor(blockX, blockZ);
    }

    private static String geoDebugString(int blockX, int blockZ) {
        return EarthGenConfig.blockToGeo(blockX, blockZ)
                .map(geo ->
                        String.format(
                                Locale.ROOT, "lat=%.5f lon=%.5f", geo.latitude(), geo.longitude()))
                .orElse("out-of-bounds");
    }

    private static double clamp(double value) {
        return Math.max(-1.0, Math.min(1.0, value));
    }

    record ColumnMetrics(float continentalness, float erosion, float weirdness, float depth) {}

    static final class RuntimeState {
        private final InlandWaterSettings inlandWaterSettings;
        private final SurfaceWaterCoverageSettings surfaceWaterCoverageSettings;
        private final BoundedDedupeSet<TileKey> knownMissingSurfaceWaterTiles;
        private final BoundedDedupeSet<TileKey> loggedFailedSurfaceWaterTiles;
        private final BoundedDedupeSet<TileKey> loggedTerrainTileFailures;
        private final BoundedDedupeSet<TileKey> loggedEcoregionTileFailures;
        private final BoundedDedupeSet<BadTerrainTileRegistry.TargetTile>
                loggedBadTerrainReplacementFailures;
        private final ThreadLocal<HotSnapshotCache> hotSnapshots;
        private final ChunkSnapshotCache snapshotCache;
        private final InlandLakeResolver inlandLakeResolver;
        private final int chunkLocalCacheEntries;
        private final int biomeLocalCacheEntries;
        private final int threadLocalIdleSeconds;

        RuntimeState(
                InlandWaterSettings inlandWaterSettings,
                SurfaceWaterCoverageSettings surfaceWaterCoverageSettings,
                BoundedDedupeSet<TileKey> knownMissingSurfaceWaterTiles,
                BoundedDedupeSet<TileKey> loggedFailedSurfaceWaterTiles,
                BoundedDedupeSet<TileKey> loggedTerrainTileFailures,
                BoundedDedupeSet<TileKey> loggedEcoregionTileFailures,
                BoundedDedupeSet<BadTerrainTileRegistry.TargetTile>
                        loggedBadTerrainReplacementFailures,
                ThreadLocal<HotSnapshotCache> hotSnapshots,
                ChunkSnapshotCache snapshotCache,
                InlandLakeResolver inlandLakeResolver,
                int chunkLocalCacheEntries,
                int biomeLocalCacheEntries,
                int threadLocalIdleSeconds) {
            this.inlandWaterSettings = inlandWaterSettings;
            this.surfaceWaterCoverageSettings = surfaceWaterCoverageSettings;
            this.knownMissingSurfaceWaterTiles = knownMissingSurfaceWaterTiles;
            this.loggedFailedSurfaceWaterTiles = loggedFailedSurfaceWaterTiles;
            this.loggedTerrainTileFailures = loggedTerrainTileFailures;
            this.loggedEcoregionTileFailures = loggedEcoregionTileFailures;
            this.loggedBadTerrainReplacementFailures = loggedBadTerrainReplacementFailures;
            this.hotSnapshots = hotSnapshots;
            this.snapshotCache = snapshotCache;
            this.inlandLakeResolver = inlandLakeResolver;
            this.chunkLocalCacheEntries = Math.max(1, chunkLocalCacheEntries);
            this.biomeLocalCacheEntries = Math.max(1, biomeLocalCacheEntries);
            this.threadLocalIdleSeconds = Math.max(0, threadLocalIdleSeconds);
        }

        InlandWaterSettings inlandWaterSettings() {
            return inlandWaterSettings;
        }

        SurfaceWaterCoverageSettings surfaceWaterCoverageSettings() {
            return surfaceWaterCoverageSettings;
        }

        BoundedDedupeSet<TileKey> knownMissingSurfaceWaterTiles() {
            return knownMissingSurfaceWaterTiles;
        }

        BoundedDedupeSet<TileKey> loggedFailedSurfaceWaterTiles() {
            return loggedFailedSurfaceWaterTiles;
        }

        BoundedDedupeSet<TileKey> loggedTerrainTileFailures() {
            return loggedTerrainTileFailures;
        }

        BoundedDedupeSet<TileKey> loggedEcoregionTileFailures() {
            return loggedEcoregionTileFailures;
        }

        BoundedDedupeSet<BadTerrainTileRegistry.TargetTile> loggedBadTerrainReplacementFailures() {
            return loggedBadTerrainReplacementFailures;
        }

        ThreadLocal<HotSnapshotCache> hotSnapshots() {
            return hotSnapshots;
        }

        ChunkSnapshotCache snapshotCache() {
            return snapshotCache;
        }

        InlandLakeResolver inlandLakeResolver() {
            return inlandLakeResolver;
        }

        long snapshotCacheMaxWeightBytes() {
            return snapshotCache.maxWeightBytes();
        }

        long snapshotCacheCurrentWeightBytes() {
            return snapshotCache.currentWeightBytes();
        }

        int snapshotCacheTtlSeconds() {
            return snapshotCache.ttlSeconds();
        }

        int chunkLocalCacheEntries() {
            return chunkLocalCacheEntries;
        }

        int biomeLocalCacheEntries() {
            return biomeLocalCacheEntries;
        }

        int threadLocalIdleSeconds() {
            return threadLocalIdleSeconds;
        }

        void clear() {
            hotSnapshots.remove();
            snapshotCache.clear();
            inlandLakeResolver.clear();
            knownMissingSurfaceWaterTiles.clear();
            loggedFailedSurfaceWaterTiles.clear();
            loggedTerrainTileFailures.clear();
            loggedEcoregionTileFailures.clear();
            loggedBadTerrainReplacementFailures.clear();
        }
    }

    private record ChunkKey(int chunkMinX, int chunkMinZ) {}

    private static final class HotSnapshotCache {
        private TerrainChunkSnapshot latest;
        private TerrainChunkSnapshot previous;

        private TerrainChunkSnapshot get(int blockX, int blockZ) {
            if (latest != null && latest.inBounds(blockX, blockZ)) {
                return latest;
            }
            if (previous != null && previous.inBounds(blockX, blockZ)) {
                TerrainChunkSnapshot promote = previous;
                previous = latest;
                latest = promote;
                return promote;
            }
            return null;
        }

        private void put(TerrainChunkSnapshot snapshot) {
            if (latest != snapshot) {
                previous = latest;
                latest = snapshot;
            }
        }
    }

    static final class ChunkSnapshotCache {
        private final long maxWeightBytes;
        private final int ttlSeconds;
        private final WeightedAccessCache<ChunkKey, TerrainChunkSnapshot> entries;
        private final ConcurrentHashMap<ChunkKey, SnapshotLock> inFlightLocks;

        ChunkSnapshotCache(long maxWeightBytes, int ttlSeconds) {
            this.maxWeightBytes = Math.max(1L, maxWeightBytes);
            this.ttlSeconds = Math.max(0, ttlSeconds);
            this.inFlightLocks = new ConcurrentHashMap<>();
            this.entries = new WeightedAccessCache<>(this.maxWeightBytes, this.ttlSeconds);
        }

        TerrainChunkSnapshot getOrBuildFor(int blockX, int blockZ, ChunkSnapshotBuilder builder) {
            ChunkKey key = new ChunkKey(chunkMinForBlock(blockX), chunkMinForBlock(blockZ));
            TerrainChunkSnapshot context = entries.getIfPresent(key);
            if (context != null) {
                return context;
            }
            // Count owners and waiters before acquiring the lock. Removing it
            // while another caller is waiting would allow two concurrent builds
            // for the same chunk after a failed build or cache eviction.
            SnapshotLock reservation =
                    inFlightLocks.compute(
                            key,
                            (ignored, current) -> {
                                SnapshotLock retained =
                                        current == null ? new SnapshotLock() : current;
                                retained.users++;
                                return retained;
                            });

            reservation.lock.lock();
            try {
                TerrainChunkSnapshot lockHit = entries.getIfPresent(key);
                if (lockHit != null) {
                    return lockHit;
                }
                TerrainChunkSnapshot loaded = builder.build(key.chunkMinX(), key.chunkMinZ());
                TerrainChunkSnapshot raced = entries.getIfPresent(key);
                if (raced != null) {
                    return raced;
                }
                entries.put(key, loaded);
                return loaded;
            } finally {
                reservation.lock.unlock();
                inFlightLocks.computeIfPresent(
                        key, (ignored, current) -> --current.users == 0 ? null : current);
            }
        }

        void clear() {
            entries.clear();
            // Active reservations release themselves after their last waiter.
        }

        long maxWeightBytes() {
            return maxWeightBytes;
        }

        int ttlSeconds() {
            return ttlSeconds;
        }

        long currentWeightBytes() {
            return entries.weightedSizeBytes();
        }

        private static int chunkMinForBlock(int blockCoord) {
            return Math.floorDiv(blockCoord, CHUNK_WIDTH) * CHUNK_WIDTH;
        }

        private static final class SnapshotLock {
            private final ReentrantLock lock = new ReentrantLock();
            // Accessed only from the inFlightLocks compute callbacks.
            private int users;
        }
    }

    @FunctionalInterface
    interface ChunkSnapshotBuilder {
        TerrainChunkSnapshot build(int chunkMinX, int chunkMinZ);
    }
}
