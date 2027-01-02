package com.github.intplex.earth.terrain;

import com.github.intplex.earth.EarthGenConfig;
import com.github.intplex.earth.biome.EcoregionBiomeMappings;

import java.nio.file.Path;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionException;
import java.util.concurrent.CompletionStage;
import java.util.concurrent.RejectedExecutionException;

public final class TerrainServices {
    private static volatile Path gameDir;
    private static volatile EarthRuntimeContext runtimeContext;
    private static volatile TerrariumRuntimeConfig runtimeConfig =
            TerrariumRuntimeConfig.defaults();
    private static volatile long runtimeGeneration;

    private TerrainServices() {}

    public static synchronized void bootstrap(Path gameDir) {
        bootstrap(gameDir, TerrariumRuntimeConfig.load(gameDir));
    }

    /**
     * Tool execution may tune download concurrency without changing retained configuration bytes.
     */
    public static synchronized void bootstrap(Path gameDir, int sharedTileThreads) {
        bootstrap(
                gameDir,
                TerrariumRuntimeConfig.load(gameDir).withSharedTileThreads(sharedTileThreads));
    }

    private static void bootstrap(Path gameDir, TerrariumRuntimeConfig config) {
        TerrainServices.gameDir = gameDir;
        TerrainServices.runtimeConfig = config;
        BadTerrainTileRegistry.initialize(gameDir);
        syncEarthProfile(EarthGenerationProfile.defaults());
        EcoregionBiomeMappings.validateStartupBiomeMapping();
        BadTerrainTileRegistry.validateStartupRegistry();
    }

    public static TerrariumTileService tileService() {
        syncEarthZoom(EarthGenConfig.activeZoom());
        return requireService(requireContext().services().tileService(), "terrain");
    }

    public static TerrariumTileService recoveryTileService() {
        return requireService(
                requireContext().services().recoveryTileService(), "bathymetry recovery");
    }

    public static EcoregionTileService ecoregionTileService() {
        return requireService(requireContext().services().ecoregionTileService(), "ecoregion");
    }

    /** Internal bridge for context-bound API queries; never initializes or changes the runtime. */
    public static CompletionStage<Integer> sampleEcoregionColorAsync(
            int blockX, int blockZ, int worldZoom, String sourceUrl) {
        TileProjection.MutablePoint point = new TileProjection.MutablePoint();
        String normalizedSourceUrl;
        try {
            normalizedSourceUrl = EcoregionTileService.normalizeBaseUrl(sourceUrl);
            if (!TileProjection.projectEcoregion(blockX, blockZ, worldZoom, point)) {
                return CompletableFuture.failedFuture(
                        new IllegalArgumentException("Position is outside the Earth bounds"));
            }
        } catch (IllegalArgumentException exception) {
            return CompletableFuture.failedFuture(exception);
        }

        EarthRuntimeContext current = runtimeContext;
        if (current == null
                || !normalizedSourceUrl.equals(
                        EcoregionTileService.normalizeBaseUrl(current.profile().biomesBaseUrl()))
                || current.services().ecoregionTileService() == null) {
            return CompletableFuture.failedFuture(
                    new TileUnavailableException(
                            "No active ecoregion service for the requested source"));
        }
        return current.services()
                .ecoregionTileService()
                .requireTileAsync(point.tileKey())
                .handle((tile, failure) -> {
                    if (failure != null) {
                        Throwable cause = failure;
                        while (cause instanceof CompletionException && cause.getCause() != null) {
                            cause = cause.getCause();
                        }
                        if (cause instanceof TileUnavailableException exception) {
                            throw exception;
                        }
                        if (cause instanceof RejectedExecutionException exception) {
                            throw new TileUnavailableException(
                                    "Ecoregion service is unavailable", exception);
                        }
                        throw new CompletionException(cause);
                    }
                    return tile.sampleColorRgb(point.pixelX(), point.pixelY());
                });
    }

    public static SurfaceWaterTileService surfaceWaterTileService() {
        syncEarthZoom(EarthGenConfig.activeZoom());
        return requireService(
                requireContext().services().surfaceWaterTileService(), "surface water");
    }

    static EarthRuntimeContext requireContext() {
        EarthRuntimeContext current = runtimeContext;
        if (current != null) {
            return current;
        }
        synchronized (TerrainServices.class) {
            current = runtimeContext;
            if (current == null) {
                syncEarthProfile(
                        EarthGenConfig.activeZoom(),
                        EarthGenConfig.activeMaxMountainY(),
                        EarthGenConfig.activeOceanFloorY(),
                        EarthGenConfig.activeSeaLevel(),
                        EarthGenConfig.activeBelowSeaHeightMode(),
                        EarthGenConfig.activeAboveSeaHeightMode());
                current = runtimeContext;
            }
        }
        if (current == null) {
            throw new IllegalStateException("Terrain services not initialized");
        }
        return current;
    }

    public static synchronized void syncEarthZoom(int zoom) {
        syncEarthProfile(
                zoom,
                EarthGenConfig.activeMaxMountainY(),
                EarthGenConfig.activeOceanFloorY(),
                EarthGenConfig.activeSeaLevel(),
                EarthGenConfig.activeBelowSeaHeightMode(),
                EarthGenConfig.activeAboveSeaHeightMode());
    }

    public static synchronized void syncEarthSettings(int zoom, int maxMountainY, int oceanFloorY) {
        syncEarthProfile(
                zoom,
                maxMountainY,
                oceanFloorY,
                EarthGenConfig.activeSeaLevel(),
                EarthGenConfig.activeBelowSeaHeightMode(),
                EarthGenConfig.activeAboveSeaHeightMode());
    }

    public static synchronized void syncEarthSettings(
            int zoom, int maxMountainY, int oceanFloorY, int seaLevel) {
        syncEarthProfile(
                zoom,
                maxMountainY,
                oceanFloorY,
                seaLevel,
                EarthGenConfig.activeBelowSeaHeightMode(),
                EarthGenConfig.activeAboveSeaHeightMode());
    }

    public static synchronized void syncEarthSettings(
            int zoom,
            int maxMountainY,
            int oceanFloorY,
            int seaLevel,
            TerrainHeightMode belowSeaHeightMode,
            TerrainHeightMode aboveSeaHeightMode) {
        syncEarthProfile(
                zoom, maxMountainY, oceanFloorY, seaLevel, belowSeaHeightMode, aboveSeaHeightMode);
    }

    public static synchronized void syncEarthProfile(EarthGenerationProfile requestedProfile) {
        EarthGenConfig.setActiveTerrainProfile(
                requestedProfile.maxMountainY(),
                requestedProfile.oceanFloorY(),
                requestedProfile.seaLevel(),
                requestedProfile.belowSeaHeightMode(),
                requestedProfile.aboveSeaHeightMode());
        EarthGenConfig.setActiveZoom(requestedProfile.zoom());
        reconcileRuntime(requestedProfile, EarthRuntimeServices.Overrides.none(), false);
    }

    public static synchronized void clearRuntimeCaches() {
        EarthRuntimeContext context = runtimeContext;
        if (context != null) {
            context.clearCaches();
        }
    }

    static TerrariumRuntimeConfig runtimeConfig() {
        TerrariumRuntimeConfig current = runtimeConfig;
        return current == null ? TerrariumRuntimeConfig.defaults() : current;
    }

    public static long runtimeGeneration() {
        return runtimeGeneration;
    }

    public static int biomeSamplingCacheEntries() {
        return requireContext().terrainRuntimeState().biomeLocalCacheEntries();
    }

    public static int samplingThreadLocalIdleSeconds() {
        return requireContext().terrainRuntimeState().threadLocalIdleSeconds();
    }

    static synchronized EarthRuntimeContext refreshRuntimeContextForTesting(
            EarthGenerationProfile profile) {
        EarthGenConfig.setActiveZoom(profile.zoom());
        EarthGenConfig.setActiveTerrainProfile(
                profile.maxMountainY(),
                profile.oceanFloorY(),
                profile.seaLevel(),
                profile.belowSeaHeightMode(),
                profile.aboveSeaHeightMode());
        reconcileRuntime(profile, EarthRuntimeServices.Overrides.none(), true);
        return runtimeContext;
    }

    static synchronized void overrideServicesForTesting(
            TerrariumTileService tileService,
            TerrariumTileService recoveryTileService,
            EcoregionTileService ecoregionTileService,
            SurfaceWaterTileService surfaceWaterTileService) {
        Map<Integer, TerrariumTileService> supplementalTerrainTileServices =
                recoveryTileService == null
                        ? Map.of()
                        : Map.of(recoveryTileService.zoom(), recoveryTileService);
        overrideSupplementalTerrainServicesForTesting(
                tileService,
                supplementalTerrainTileServices,
                ecoregionTileService,
                surfaceWaterTileService);
    }

    static synchronized void overrideSupplementalTerrainServicesForTesting(
            TerrariumTileService tileService,
            Map<Integer, TerrariumTileService> supplementalTerrainTileServices,
            EcoregionTileService ecoregionTileService,
            SurfaceWaterTileService surfaceWaterTileService) {
        EarthGenerationProfile profile = profileFromActiveConfig();
        reconcileRuntime(
                profile,
                new EarthRuntimeServices.Overrides(
                        tileService,
                        supplementalTerrainTileServices,
                        ecoregionTileService,
                        surfaceWaterTileService),
                false);
    }

    static synchronized void resetForTesting() {
        shutdown();
        gameDir = null;
        runtimeConfig = TerrariumRuntimeConfig.defaults();
        EarthGenConfig.setActiveZoom(EarthGenConfig.DEFAULT_ZOOM);
        EarthGenConfig.resetActiveTerrainProfile();
        BadTerrainTileRegistry.resetForTesting();
    }

    public static synchronized void shutdown() {
        BadTerrainTileRegistry.shutdown();
        EarthRuntimeContext context = runtimeContext;
        runtimeContext = null;
        if (context != null) {
            context.clearCaches();
            context.services().closeAll();
        }
    }

    private static synchronized void reconcileRuntime(
            EarthGenerationProfile requestedProfile,
            EarthRuntimeServices.Overrides overrides,
            boolean forceRebuild) {
        TerrariumRuntimeConfig currentRuntimeConfig = runtimeConfig();
        EarthRuntimeContext previousContext = runtimeContext;
        EarthRuntimeServices previousServices =
                previousContext != null ? previousContext.services() : EarthRuntimeServices.empty();
        boolean profileChanged =
                previousContext == null || !requestedProfile.equals(previousContext.profile());

        if (!forceRebuild
                && !profileChanged
                && (overrides == null || !overrides.hasAny())
                && previousContext != null
                && (gameDir == null || hasInitializedServices(previousServices))) {
            return;
        }

        EarthRuntimeServices nextServices =
                resolveServices(
                        previousContext,
                        previousServices,
                        requestedProfile,
                        currentRuntimeConfig,
                        forceRebuild);
        if (overrides != null && overrides.hasAny()) {
            nextServices = nextServices.withOverrides(overrides);
        }

        installRuntimeContext(requestedProfile, nextServices);
        if (previousContext != null) {
            previousServices.closeReplacedBy(nextServices);
        }
    }

    private static EarthRuntimeServices resolveServices(
            EarthRuntimeContext previousContext,
            EarthRuntimeServices previousServices,
            EarthGenerationProfile requestedProfile,
            TerrariumRuntimeConfig runtimeConfig,
            boolean forceRebuild) {
        Path currentGameDir = gameDir;
        if (currentGameDir == null) {
            return previousContext == null ? EarthRuntimeServices.empty() : previousServices;
        }
        if (previousContext == null || forceRebuild || !hasInitializedServices(previousServices)) {
            return EarthRuntimeServices.create(currentGameDir, requestedProfile, runtimeConfig);
        }
        EarthGenerationProfile previous = previousContext.profile();
        if (previous.zoom() != requestedProfile.zoom()
                || !previous.terrainBaseUrl().equals(requestedProfile.terrainBaseUrl())
                || !previous.biomesBaseUrl().equals(requestedProfile.biomesBaseUrl())
                || !previous.surfaceWaterBaseUrl().equals(requestedProfile.surfaceWaterBaseUrl())
                || !runtimeConfig
                        .coastlineBaseUrl(previous)
                        .equals(runtimeConfig.coastlineBaseUrl(requestedProfile))) {
            return EarthRuntimeServices.create(currentGameDir, requestedProfile, runtimeConfig);
        }
        return previousServices;
    }

    private static <T> T requireService(T service, String label) {
        if (service == null) {
            throw new IllegalStateException(label + " tile service not initialized");
        }
        return service;
    }

    private static void installRuntimeContext(
            EarthGenerationProfile profile, EarthRuntimeServices services) {
        EarthRuntimeContext previous = runtimeContext;
        runtimeContext =
                new EarthRuntimeContext(
                        profile,
                        services,
                        TerrainService.newRuntimeState(runtimeConfig(), profile.inlandWater()));
        runtimeGeneration++;
        if (previous != null) {
            previous.clearCaches();
        }
    }

    private static EarthGenerationProfile profileFromActiveConfig() {
        EarthGenerationProfile currentProfile =
                runtimeContext != null
                        ? runtimeContext.profile()
                        : EarthGenerationProfile.defaults();
        return currentProfile.withTerrainShape(
                EarthGenConfig.activeZoom(),
                EarthGenConfig.activeMaxMountainY(),
                EarthGenConfig.activeOceanFloorY(),
                EarthGenConfig.activeSeaLevel(),
                EarthGenConfig.activeBelowSeaHeightMode(),
                EarthGenConfig.activeAboveSeaHeightMode());
    }

    private static EarthGenerationProfile syncEarthProfile(
            int zoom,
            int maxMountainY,
            int oceanFloorY,
            int seaLevel,
            TerrainHeightMode belowSeaHeightMode,
            TerrainHeightMode aboveSeaHeightMode) {
        EarthGenerationProfile baseProfile =
                runtimeContext != null
                        ? runtimeContext.profile()
                        : EarthGenerationProfile.defaults();
        EarthGenerationProfile requestedProfile =
                baseProfile.withTerrainShape(
                        zoom,
                        maxMountainY,
                        oceanFloorY,
                        seaLevel,
                        belowSeaHeightMode,
                        aboveSeaHeightMode);
        syncEarthProfile(requestedProfile);
        return requestedProfile;
    }

    private static boolean hasInitializedServices(EarthRuntimeServices services) {
        return services.tileService() != null
                && services.ecoregionTileService() != null
                && services.surfaceWaterTileService() != null;
    }
}
