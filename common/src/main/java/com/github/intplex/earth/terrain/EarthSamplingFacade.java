package com.github.intplex.earth.terrain;

import com.github.intplex.earth.EarthGenConfig;

import java.util.LinkedHashMap;
import java.util.Map;
import java.util.OptionalDouble;
import java.util.OptionalInt;

public final class EarthSamplingFacade {
    private static final String ERROR_SURFACE_WATER_MISSING =
            errorLabel("surface_water", "missing");
    private static final ThreadLocal<ChunkCacheState> CHUNK_LOCAL_CACHES =
            ThreadLocal.withInitial(ChunkCacheState::new);
    private static final ThreadLocal<MutableTerrainProbe> TERRAIN_PROBE_SCRATCH =
            ThreadLocal.withInitial(MutableTerrainProbe::new);

    private EarthSamplingFacade() {}

    public static EarthSamplingResult.TerrainProbe sampleTerrain(
            int blockX, int blockZ, LocalTileCaches localCaches) {
        return sampleTerrain(TerrainServices.requireContext(), blockX, blockZ, localCaches);
    }

    static EarthSamplingResult.TerrainProbe sampleTerrain(
            EarthRuntimeContext context, int blockX, int blockZ, LocalTileCaches localCaches) {
        MutableTerrainProbe mutableProbe = TERRAIN_PROBE_SCRATCH.get();
        sampleTerrainInternal(context, blockX, blockZ, false, 0, localCaches, mutableProbe, null);
        return mutableProbe.toProbe();
    }

    public static EarthSamplingResult.TerrainProbe sampleTerrainWithEcoregionColorHint(
            int blockX, int blockZ, int ecoregionColorRgb, LocalTileCaches localCaches) {
        MutableTerrainProbe mutableProbe = TERRAIN_PROBE_SCRATCH.get();
        sampleTerrainInternal(
                TerrainServices.requireContext(),
                blockX,
                blockZ,
                true,
                ecoregionColorRgb,
                localCaches,
                mutableProbe,
                null);
        return mutableProbe.toProbe();
    }

    static void sampleTerrainInto(
            EarthRuntimeContext context,
            int blockX,
            int blockZ,
            LocalTileCaches localCaches,
            MutableTerrainProbe out) {
        sampleTerrainInternal(context, blockX, blockZ, false, 0, localCaches, out, null);
    }

    /**
     * Explicitly replays the production sampler for diagnostic evidence. The returned decision
     * chain belongs to this observation, not the original chunk generation. Callers must bound
     * their coordinate selection.
     */
    public static TerrainSampleProvenance replayTerrainSample(
            int blockX, int blockZ, LocalTileCaches localCaches) {
        if (!TerrainSampleProvenance.enabled()) {
            throw new IllegalStateException(
                    "Source provenance requires -D"
                            + TerrainSampleProvenance.ENABLE_PROPERTY
                            + "=true");
        }
        return replayTerrainSample(blockX, blockZ, localCaches, TerrainSampleProvenance.PHASE);
    }

    /** Explicit bounded tool replay; the sampler runs before snapshot-level refinement. */
    public static TerrainSampleProvenance replayPreviewTerrainSample(
            int blockX, int blockZ, LocalTileCaches localCaches) {
        return replayTerrainSample(
                blockX, blockZ, localCaches, TerrainSampleProvenance.PREVIEW_PHASE);
    }

    private static TerrainSampleProvenance replayTerrainSample(
            int blockX, int blockZ, LocalTileCaches localCaches, String phase) {
        EarthRuntimeContext context = TerrainServices.requireContext();
        TerrainSampleProvenance.Builder trace =
                new TerrainSampleProvenance.Builder(
                        blockX, blockZ, context.profile().zoom(), phase);
        MutableTerrainProbe probe = new MutableTerrainProbe();
        // Reuse decoded tiles, but visit recovery pixels for this exact replay
        // rather than inheriting an earlier column's zero-neighborhood memo.
        localCaches.resetTransientRecoveryCache();
        sampleTerrainInternal(context, blockX, blockZ, false, 0, localCaches, probe, trace);
        return trace.finish(probe.toProbe());
    }

    public static EarthSamplingResult.EcoregionProbe sampleEcoregionColor(
            int blockX, int blockZ, LocalTileCaches localCaches) {
        return sampleEcoregionColor(TerrainServices.requireContext(), blockX, blockZ, localCaches);
    }

    static EarthSamplingResult.EcoregionProbe sampleEcoregionColor(
            EarthRuntimeContext context, int blockX, int blockZ, LocalTileCaches localCaches) {
        TerrainService.RuntimeState runtimeState = context.terrainRuntimeState();
        int zoom = context.profile().zoom();
        if (!TileProjection.projectEcoregion(blockX, blockZ, zoom, localCaches.ecoregionPoint())) {
            return EarthSamplingResult.EcoregionProbe.outOfBounds();
        }

        TileKey tileKey = localCaches.ecoregionPoint().tileKey();
        int pixelX = localCaches.ecoregionPoint().pixelX();
        int pixelY = localCaches.ecoregionPoint().pixelY();

        EcoregionTile tile =
                ecoregionTileFromCacheOrLoad(
                        localCaches, context, runtimeState, tileKey, blockX, blockZ);
        int colorRgb = tile.sampleColorRgb(pixelX, pixelY);
        return new EarthSamplingResult.EcoregionProbe(
                EarthSamplingResult.EcoregionStatus.SAMPLED,
                colorRgb,
                tileKey,
                pixelX,
                pixelY,
                null);
    }

    /**
     * Direct seasonality reading. The terrain sampler additionally resolves coarse inland coverage.
     */
    public static EarthSamplingResult.SurfaceWaterProbe sampleSurfaceWater(
            int blockX, int blockZ, LocalTileCaches localCaches) {
        return sampleSurfaceWater(TerrainServices.requireContext(), blockX, blockZ, localCaches);
    }

    static EarthSamplingResult.SurfaceWaterProbe sampleSurfaceWater(
            EarthRuntimeContext context, int blockX, int blockZ, LocalTileCaches localCaches) {
        TerrainService.RuntimeState runtimeState = context.terrainRuntimeState();
        int waterZoom = EarthGenConfig.waterSourceZoomForWorldZoom(context.profile().zoom());
        SurfaceWaterTileLookup tileLookup =
                waterTileAt(context, blockX, blockZ, waterZoom, localCaches);
        if (tileLookup.status() == EarthSamplingResult.SurfaceWaterStatus.OUT_OF_BOUNDS) {
            return EarthSamplingResult.SurfaceWaterProbe.OUT_OF_BOUNDS;
        }

        TileKey waterTileKey = localCaches.surfaceWaterPoint().tileKey();
        int pixelX = localCaches.surfaceWaterPoint().pixelX();
        int pixelY = localCaches.surfaceWaterPoint().pixelY();
        SurfaceWaterTile waterTile = tileLookup.tile();
        boolean isWater =
                waterTile != null
                        && waterTile.isWaterAt(
                                pixelX,
                                pixelY,
                                runtimeState.inlandWaterSettings().minWaterMonths());
        return new EarthSamplingResult.SurfaceWaterProbe(
                tileLookup.status,
                isWater,
                tileLookup.dataAvailable(),
                waterTileKey,
                pixelX,
                pixelY,
                tileLookup.error);
    }

    static LocalTileCaches chunkLocalCaches() {
        ChunkCacheState state = CHUNK_LOCAL_CACHES.get();
        EarthRuntimeContext context = TerrainServices.requireContext();
        TerrainService.RuntimeState runtimeState = context.terrainRuntimeState();
        long generation = TerrainServices.runtimeGeneration();
        long nowNanos = System.nanoTime();
        SourceInputObservation.Observer observer = SourceInputObservation.current();
        if (state.observer != observer) {
            // Reused tool threads must demand their decoded tiles again in each inventory scope.
            state.caches().clear();
            state.observer = observer;
        }
        if (state.runtimeGeneration() != generation) {
            state.recreateCaches(runtimeState.chunkLocalCacheEntries());
            state.setRuntimeGeneration(generation);
        } else if (state.maxEntriesPerLayer() != runtimeState.chunkLocalCacheEntries()) {
            state.recreateCaches(runtimeState.chunkLocalCacheEntries());
        } else if (isIdleExpired(
                state.lastAccessNanos(), runtimeState.threadLocalIdleSeconds(), nowNanos)) {
            state.caches().clear();
        }
        state.setLastAccessNanos(nowNanos);
        return state.caches();
    }

    private static void sampleTerrainInternal(
            EarthRuntimeContext context,
            int blockX,
            int blockZ,
            boolean hasEcoregionColorHint,
            int ecoregionColorHint,
            LocalTileCaches localCaches,
            MutableTerrainProbe out,
            TerrainSampleProvenance.Builder trace) {
        TerrainService.RuntimeState runtimeState = context.terrainRuntimeState();
        int zoom = context.profile().zoom();
        if (!TileProjection.projectTerrain(blockX, blockZ, zoom, localCaches.terrainPoint())) {
            out.set(false, EarthGenConfig.MIN_Y, false, false, true);
            return;
        }

        TileKey terrainTileKey = localCaches.terrainPoint().tileKey();
        int terrainPixelX =
                TerrariumSeamPatch.patchedPixelX(
                        zoom, terrainTileKey, localCaches.terrainPoint().pixelX());
        int terrainPixelY = localCaches.terrainPoint().pixelY();
        if (trace != null) {
            trace.projectedX = localCaches.terrainPoint().pixelX();
            trace.projectedY = terrainPixelY;
        }

        TerrariumTile terrainTile =
                terrainTileFromCacheOrLoad(
                        localCaches, context, runtimeState, terrainTileKey, blockX, blockZ);
        double meters = terrainTile.sampleMeters(terrainPixelX, terrainPixelY);
        if (trace != null) {
            trace.primary(terrainTile, terrainPixelX, terrainPixelY, meters);
        }
        // A point-specific coast rule takes precedence over a tile-wide depth override.
        OsmCoastlineResolver resolver = context.services().coastline();
        OptionalInt coastZoom =
                resolver == null
                        ? OptionalInt.empty()
                        : BadTerrainTileRegistry.coastlineSourceZoomFor(zoom, blockX, blockZ);
        OptionalInt sourceZoomOverride =
                coastZoom.isPresent()
                        ? coastZoom
                        : BadTerrainTileRegistry.sourceZoomFor(zoom, terrainTileKey);
        OsmCoastlineResolver.Resolution coastline = null;
        if (coastZoom.isPresent()) {
            int sourceZoom = coastZoom.getAsInt();
            coastline =
                    resolver.resolve(
                            blockX,
                            blockZ,
                            zoom,
                            sourceZoom,
                            meters,
                            configuredSourceSampler(context, localCaches, blockX, blockZ, trace),
                            meters > 0.0
                                    ? null
                                    : primaryLandBoundarySampler(context, localCaches, trace),
                            trace);
            meters = coastline.meters();
        } else if (trace != null && sourceZoomOverride.isPresent() && meters > 0.0) {
            trace.configured =
                    new TerrainSampleProvenance.RecoveryDecision(
                            "positive-input-preserved", sourceZoomOverride.getAsInt(), meters);
        } else if (sourceZoomOverride.isPresent() && meters <= 0.0) {
            int sourceZoom = sourceZoomOverride.getAsInt();
            var sourceSampler =
                    configuredSourceSampler(context, localCaches, blockX, blockZ, trace);
            OptionalDouble replacementMeters =
                    OceanBathymetryRecovery.sampleBilinearMeters(
                            blockX,
                            blockZ,
                            zoom,
                            sourceZoom,
                            (key, x, y) -> sourceSampler.sampleMeters(sourceZoom, key, x, y),
                            OceanBathymetryRecovery.InterpolationClamp.OCEAN_ONLY);
            if (replacementMeters.isPresent()) {
                double replacement = replacementMeters.getAsDouble();
                // A coarse shoreline or missing bathymetry must not turn an
                // already submerged primary column into exposed sea-level ground.
                if (meters < 0.0 && replacement >= 0.0) {
                    if (trace != null) {
                        trace.configured =
                                new TerrainSampleProvenance.RecoveryDecision(
                                        "negative-input-preserved", sourceZoom, meters);
                    }
                } else {
                    meters = replacement;
                    if (trace != null) {
                        trace.configured =
                                new TerrainSampleProvenance.RecoveryDecision(
                                        "applied", sourceZoom, meters);
                    }
                }
            } else {
                BadTerrainTileRegistry.TargetTile targetTile =
                        new BadTerrainTileRegistry.TargetTile(zoom, terrainTileKey);
                if (runtimeState.loggedBadTerrainReplacementFailures().markIfNew(targetTile)) {
                    TerrainService.logWarn(
                            "Bad terrain tile replacement failed target={} source_zoom={} context={}",
                            targetTile,
                            sourceZoom,
                            TerrainService.sampleContextLabel(terrainTileKey, blockX, blockZ));
                }
                throw new IllegalStateException(
                        "Required terrain replacement unavailable: "
                                + targetTile
                                + " source_zoom="
                                + sourceZoom);
            }
        }

        boolean needsSurfaceWaterForRecovery =
                coastline == null && OceanBathymetryRecovery.shouldAttemptRecovery(zoom, meters);
        if (trace != null && coastline != null) {
            trace.automatic =
                    new TerrainSampleProvenance.RecoveryDecision(
                            "osm-coastline-resolved", null, null);
        } else if (trace != null && !needsSurfaceWaterForRecovery) {
            trace.automatic =
                    new TerrainSampleProvenance.RecoveryDecision(
                            OceanBathymetryRecovery.isRecoveryActiveForZoom(zoom)
                                    ? "nonzero-input"
                                    : "zoom-below-recovery-range",
                            null,
                            null);
        }
        boolean needsSurfaceWaterForInlandAnalysis = runtimeState.inlandWaterSettings().enabled();
        boolean sampleWater = needsSurfaceWaterForRecovery || needsSurfaceWaterForInlandAnalysis;
        int waterZoom = EarthGenConfig.waterSourceZoomForWorldZoom(zoom);
        int minMonths = runtimeState.inlandWaterSettings().minWaterMonths();
        SurfaceWaterTile waterTile =
                sampleWater
                        ? waterTileAt(context, blockX, blockZ, waterZoom, localCaches).tile()
                        : null;
        int waterX = localCaches.surfaceWaterPoint().pixelX();
        int waterY = localCaches.surfaceWaterPoint().pixelY();
        boolean seasonalWater = waterTile != null && waterTile.isWaterAt(waterX, waterY, minMonths);
        boolean pixelKnown = waterTile != null && waterTile.isKnownAt(waterX, waterY);
        if (sampleWater && trace != null) {
            trace.sampledWater = seasonalWater;
            trace.sampledWaterAvailable = waterTile != null;
            trace.sampledWaterPixelKnown = pixelKnown;
        }

        if (needsSurfaceWaterForRecovery) {
            meters =
                    TerrainBathymetryRecovery.applyIfEligible(
                            blockX,
                            blockZ,
                            zoom,
                            meters,
                            () ->
                                    resolveEcoregionGate(
                                            context,
                                            runtimeState,
                                            blockX,
                                            blockZ,
                                            hasEcoregionColorHint,
                                            ecoregionColorHint,
                                            localCaches),
                            () -> seasonalWater,
                            localCaches.recoverySampleCache(),
                            (sourceZoom, recoveryTileKey, localX, localY) -> {
                                TerrariumTile recoveryTile =
                                        sourceTerrainTileFromCacheOrLoad(
                                                localCaches,
                                                context,
                                                runtimeState,
                                                sourceZoom,
                                                recoveryTileKey,
                                                blockX,
                                                blockZ);
                                double sampled = recoveryTile.sampleMeters(localX, localY);
                                if (trace != null) {
                                    trace.fallback(
                                            "automatic-bathymetry",
                                            sourceZoom,
                                            recoveryTile,
                                            localX,
                                            localY,
                                            sampled);
                                }
                                return sampled;
                            },
                            trace == null
                                    ? null
                                    : (reason, recoveredMeters) -> {
                                        Integer sourceZoom =
                                                "applied".equals(reason)
                                                                && !trace.fallback.isEmpty()
                                                        ? trace.fallback.getLast().zoom()
                                                        : null;
                                        trace.automatic =
                                                new TerrainSampleProvenance.RecoveryDecision(
                                                        reason, sourceZoom, recoveredMeters);
                                    });
        }

        int terrainY =
                coastline != null
                        ? coastline.terrainY(context.profile())
                        : EarthGenConfig.mapMetersToTerrainY(meters);
        if (trace != null) {
            trace.effectiveMeters = meters;
        }
        boolean ocean = coastline != null ? coastline.ocean() : meters <= 0.0;
        if (needsSurfaceWaterForInlandAnalysis) {
            boolean rawWater =
                    seasonalWater
                            && (ocean
                                    || acceptsInlandWater(
                                            context,
                                            localCaches,
                                            blockX,
                                            blockZ,
                                            waterZoom,
                                            waterTile,
                                            waterX,
                                            waterY,
                                            minMonths));
            out.set(true, terrainY, ocean, rawWater, waterTile != null, pixelKnown);
            out.seasonalWater = seasonalWater;
            return;
        }
        out.set(true, terrainY, ocean, false, true);
    }

    private static OceanBathymetryRecovery.SourceZoomMetersSampler configuredSourceSampler(
            EarthRuntimeContext context,
            LocalTileCaches caches,
            int blockX,
            int blockZ,
            TerrainSampleProvenance.Builder trace) {
        return (sourceZoom, key, x, y) -> {
            TerrariumTile tile =
                    sourceTerrainTileFromCacheOrLoad(
                            caches,
                            context,
                            context.terrainRuntimeState(),
                            sourceZoom,
                            key,
                            blockX,
                            blockZ);
            double sampled = tile.sampleMeters(x, y);
            if (trace != null) {
                trace.fallback(
                        sourceZoom > context.profile().zoom()
                                ? "land-elevation-recovery"
                                : "configured-override",
                        sourceZoom,
                        tile,
                        x,
                        y,
                        sampled);
            }
            return sampled;
        };
    }

    private static LandElevationBoundary.PrimarySampler primaryLandBoundarySampler(
            EarthRuntimeContext context,
            LocalTileCaches caches,
            TerrainSampleProvenance.Builder trace) {
        return (x, z) -> {
            int zoom = context.profile().zoom();
            TileProjection.MutablePoint point = caches.landBoundaryPoint;
            if (!TileProjection.projectTerrain(x, z, zoom, point)) {
                return null;
            }
            TileKey key = point.tileKey();
            TerrariumTile tile =
                    terrainTileFromCacheOrLoad(
                            caches, context, context.terrainRuntimeState(), key, x, z);
            int pixelX = TerrariumSeamPatch.patchedPixelX(zoom, key, point.pixelX());
            double meters = tile.sampleMeters(pixelX, point.pixelY());
            if (trace != null && meters > 0.0) {
                trace.fallback("land-boundary-primary", zoom, tile, pixelX, point.pixelY(), meters);
            }
            return meters;
        };
    }

    private static boolean acceptsInlandWater(
            EarthRuntimeContext context,
            LocalTileCaches caches,
            int blockX,
            int blockZ,
            int zoom,
            SurfaceWaterTile tile,
            int pixelX,
            int pixelY,
            int minMonths) {
        return InlandWaterCoverage.accepts(
                zoom,
                tile.opacityBandAt(pixelX, pixelY),
                (dx, dz) -> {
                    int x = pixelX + dx;
                    int y = pixelY + dz;
                    if (x >= 0
                            && y >= 0
                            && x < EarthGenConfig.TILE_SIZE
                            && y < EarthGenConfig.TILE_SIZE) {
                        return tile.waterOpacityAt(x, y, minMonths);
                    }
                    // Only a tile seam requires a new projection. Keep the center
                    // coordinates independent of the reusable scratch point.
                    SurfaceWaterTile adjacent =
                            waterTileAt(context, blockX + dx, blockZ + dz, zoom, caches).tile();
                    TileProjection.MutablePoint point = caches.surfaceWaterPoint();
                    return adjacent == null
                            ? InlandWaterCoverage.UNAVAILABLE
                            : adjacent.waterOpacityAt(point.pixelX(), point.pixelY(), minMonths);
                });
    }

    private static SurfaceWaterTileLookup waterTileAt(
            EarthRuntimeContext context,
            int blockX,
            int blockZ,
            int waterZoom,
            LocalTileCaches localCaches) {
        TerrainService.RuntimeState runtimeState = context.terrainRuntimeState();
        if (!TileProjection.projectSurfaceWater(
                blockX, blockZ, waterZoom, localCaches.surfaceWaterPoint())) {
            return SurfaceWaterTileLookup.OUT_OF_BOUNDS;
        }
        return surfaceWaterTileLookupFromCacheOrLoad(
                localCaches,
                context,
                runtimeState,
                localCaches.surfaceWaterPoint().tileKey(),
                waterZoom,
                blockX,
                blockZ);
    }

    private static TerrainBathymetryRecovery.EcoregionGate resolveEcoregionGate(
            EarthRuntimeContext context,
            TerrainService.RuntimeState runtimeState,
            int blockX,
            int blockZ,
            boolean hasEcoregionColorHint,
            int ecoregionColorHint,
            LocalTileCaches localCaches) {
        if (hasEcoregionColorHint) {
            return OceanBathymetryRecovery.isEcoregionNoDataColor(ecoregionColorHint)
                    ? TerrainBathymetryRecovery.EcoregionGate.NO_DATA
                    : TerrainBathymetryRecovery.EcoregionGate.NOT_NO_DATA;
        }
        int zoom = context.profile().zoom();
        if (!TileProjection.projectEcoregion(blockX, blockZ, zoom, localCaches.ecoregionPoint())) {
            return TerrainBathymetryRecovery.EcoregionGate.UNAVAILABLE;
        }
        TileKey ecoregionTileKey = localCaches.ecoregionPoint().tileKey();
        EcoregionTile ecoregionTile =
                ecoregionTileFromCacheOrLoad(
                        localCaches, context, runtimeState, ecoregionTileKey, blockX, blockZ);
        int sampledRgb =
                ecoregionTile.sampleColorRgb(
                        localCaches.ecoregionPoint().pixelX(),
                        localCaches.ecoregionPoint().pixelY());
        return OceanBathymetryRecovery.isEcoregionNoDataColor(sampledRgb)
                ? TerrainBathymetryRecovery.EcoregionGate.NO_DATA
                : TerrainBathymetryRecovery.EcoregionGate.NOT_NO_DATA;
    }

    private static TerrariumTile terrainTileFromCacheOrLoad(
            LocalTileCaches localCaches,
            EarthRuntimeContext context,
            TerrainService.RuntimeState runtimeState,
            TileKey tileKey,
            int blockX,
            int blockZ) {
        return getCachedTile(
                localCaches.primaryTerrainTiles,
                tileKey,
                () -> loadTerrainTile(context, runtimeState, tileKey, blockX, blockZ));
    }

    private static TerrariumTile sourceTerrainTileFromCacheOrLoad(
            LocalTileCaches localCaches,
            EarthRuntimeContext context,
            TerrainService.RuntimeState runtimeState,
            int sourceZoom,
            TileKey tileKey,
            int blockX,
            int blockZ) {
        return getCachedTile(
                localCaches.sourceTerrainTiles,
                new SourceTileKey(sourceZoom, tileKey),
                () ->
                        loadSourceTerrainTile(
                                context, runtimeState, sourceZoom, tileKey, blockX, blockZ));
    }

    private static EcoregionTile ecoregionTileFromCacheOrLoad(
            LocalTileCaches localCaches,
            EarthRuntimeContext context,
            TerrainService.RuntimeState runtimeState,
            TileKey tileKey,
            int blockX,
            int blockZ) {
        return getCachedTile(
                localCaches.ecoregionTiles,
                tileKey,
                () -> loadEcoregionTile(context, runtimeState, tileKey, blockX, blockZ));
    }

    private static SurfaceWaterTileLookup surfaceWaterTileLookupFromCacheOrLoad(
            LocalTileCaches localCaches,
            EarthRuntimeContext context,
            TerrainService.RuntimeState runtimeState,
            TileKey tileKey,
            int waterZoom,
            int blockX,
            int blockZ) {
        SurfaceWaterTileLookup cached = localCaches.surfaceWaterTiles.get(tileKey);
        if (cached != null) {
            return cached;
        }
        SurfaceWaterTileLookup loaded =
                loadSurfaceWaterTile(context, runtimeState, tileKey, waterZoom, blockX, blockZ);
        localCaches.surfaceWaterTiles.put(tileKey, loaded);
        return loaded;
    }

    private static <K, T> T getCachedTile(Map<K, T> cache, K key, Loader<T> loader) {
        T cached = cache.get(key);
        if (cached != null) {
            return cached;
        }

        T loaded = loader.load();
        cache.put(key, loaded);
        return loaded;
    }

    private static TerrariumTile loadTerrainTile(
            EarthRuntimeContext context,
            TerrainService.RuntimeState runtimeState,
            TileKey tileKey,
            int blockX,
            int blockZ) {
        try {
            return context.services().tileService().requireTile(tileKey);
        } catch (TileUnavailableException exception) {
            String sampleContext = TerrainService.sampleContextLabel(tileKey, blockX, blockZ);
            if (runtimeState.loggedTerrainTileFailures().markIfNew(tileKey)) {
                TerrainService.logWarn(
                        "Required terrain tile fetch/decode failure; generation aborted: {} context={}",
                        exception.toString(),
                        sampleContext,
                        exception);
            }
            // Propagate through snapshot construction and the generation future.
            // A missing elevation must never become a cached sea-level surface.
            throw new TileUnavailableException(
                    "Required terrain elevation unavailable; generation aborted: " + sampleContext,
                    exception);
        }
    }

    private static TerrariumTile loadSourceTerrainTile(
            EarthRuntimeContext context,
            TerrainService.RuntimeState runtimeState,
            int sourceZoom,
            TileKey tileKey,
            int blockX,
            int blockZ) {
        TerrariumTileService sourceService =
                context.services().terrainSourceTileService(sourceZoom);
        try {
            if (sourceService == null) {
                throw new IllegalStateException(
                        "Terrain source tile service unavailable at zoom " + sourceZoom);
            }
            return sourceService.requireTile(tileKey);
        } catch (TileUnavailableException exception) {
            String sampleContext =
                    "source_zoom="
                            + sourceZoom
                            + " "
                            + TerrainService.sampleContextLabel(tileKey, blockX, blockZ);
            if (runtimeState.loggedTerrainTileFailures().markIfNew(tileKey)) {
                TerrainService.logWarn(
                        "Required terrain source tile fetch/decode failure; generation aborted: {} context={}",
                        exception.toString(),
                        sampleContext,
                        exception);
            }
            throw new TileUnavailableException(
                    "Required terrain source elevation unavailable; generation aborted: "
                            + sampleContext,
                    exception);
        }
    }

    private static EcoregionTile loadEcoregionTile(
            EarthRuntimeContext context,
            TerrainService.RuntimeState runtimeState,
            TileKey tileKey,
            int blockX,
            int blockZ) {
        try {
            return context.services().ecoregionTileService().requireTile(tileKey);
        } catch (TileUnavailableException exception) {
            String sampleContext = TerrainService.sampleContextLabel(tileKey, blockX, blockZ);
            if (runtimeState.loggedEcoregionTileFailures().markIfNew(tileKey)) {
                TerrainService.logWarn(
                        "Required ecoregion tile fetch/decode failure; generation aborted: {} context={}",
                        exception.toString(),
                        sampleContext,
                        exception);
            }
            throw new TileUnavailableException(
                    "Required ecoregion data unavailable; generation aborted: " + sampleContext,
                    exception);
        }
    }

    private static SurfaceWaterTileLookup loadSurfaceWaterTile(
            EarthRuntimeContext context,
            TerrainService.RuntimeState runtimeState,
            TileKey tileKey,
            int waterZoom,
            int blockX,
            int blockZ) {
        if (!runtimeState.surfaceWaterCoverageSettings().intersectsTile(tileKey, waterZoom)) {
            return SurfaceWaterTileLookup.OUTSIDE_COVERAGE;
        }
        if (runtimeState.knownMissingSurfaceWaterTiles().contains(tileKey)) {
            SourceInputObservation.Observer observer = SourceInputObservation.current();
            if (observer != null) {
                observer.observe(
                        new SourceInputObservation.Descriptor(
                                "surface-water",
                                context.profile().surfaceWaterBaseUrl(),
                                waterZoom),
                        tileKey,
                        null,
                        "missing",
                        "known-missing-memory");
            }
            return SurfaceWaterTileLookup.MISSING;
        }
        try {
            return SurfaceWaterTileLookup.available(
                    context.services().surfaceWaterTileService().requireTile(tileKey));
        } catch (RemotePngTileStore.MissingTileException ignored) {
            runtimeState.knownMissingSurfaceWaterTiles().markIfNew(tileKey);
            return SurfaceWaterTileLookup.MISSING;
        } catch (TileUnavailableException exception) {
            String sampleContext = TerrainService.sampleContextLabel(tileKey, blockX, blockZ);
            if (runtimeState.loggedFailedSurfaceWaterTiles().markIfNew(tileKey)) {
                TerrainService.logWarn(
                        "Required surface water tile fetch/decode failure; generation aborted: {} context={}",
                        exception.toString(),
                        sampleContext,
                        exception);
            }
            throw new TileUnavailableException(
                    "Required surface water data unavailable; generation aborted: " + sampleContext,
                    exception);
        }
    }

    private record SurfaceWaterTileLookup(
            EarthSamplingResult.SurfaceWaterStatus status, SurfaceWaterTile tile, String error) {
        private static final SurfaceWaterTileLookup OUT_OF_BOUNDS =
                new SurfaceWaterTileLookup(
                        EarthSamplingResult.SurfaceWaterStatus.OUT_OF_BOUNDS, null, null);
        private static final SurfaceWaterTileLookup MISSING =
                new SurfaceWaterTileLookup(
                        EarthSamplingResult.SurfaceWaterStatus.MISSING,
                        null,
                        ERROR_SURFACE_WATER_MISSING);
        private static final SurfaceWaterTileLookup OUTSIDE_COVERAGE =
                new SurfaceWaterTileLookup(
                        EarthSamplingResult.SurfaceWaterStatus.OUTSIDE_COVERAGE, null, null);

        private static SurfaceWaterTileLookup available(SurfaceWaterTile tile) {
            return new SurfaceWaterTileLookup(
                    EarthSamplingResult.SurfaceWaterStatus.AVAILABLE, tile, null);
        }

        private boolean dataAvailable() {
            return status == EarthSamplingResult.SurfaceWaterStatus.AVAILABLE && tile != null;
        }
    }

    private static String errorLabel(String layer, String reason) {
        return layer + "_" + reason;
    }

    @FunctionalInterface
    private interface Loader<T> {
        T load();
    }

    static final class MutableTerrainProbe {
        private boolean inBounds;
        private int terrainY;
        private boolean ocean;
        private boolean rawSurfaceWater;
        private boolean seasonalWater;
        private boolean surfaceWaterDataAvailable;
        private boolean surfaceWaterPixelKnown;

        void set(
                boolean inBounds,
                int terrainY,
                boolean ocean,
                boolean rawSurfaceWater,
                boolean surfaceWaterDataAvailable) {
            set(inBounds, terrainY, ocean, rawSurfaceWater, surfaceWaterDataAvailable, false);
        }

        void set(
                boolean inBounds,
                int terrainY,
                boolean ocean,
                boolean rawSurfaceWater,
                boolean surfaceWaterDataAvailable,
                boolean surfaceWaterPixelKnown) {
            this.inBounds = inBounds;
            this.terrainY = terrainY;
            this.ocean = ocean;
            this.rawSurfaceWater = rawSurfaceWater;
            this.seasonalWater = rawSurfaceWater;
            this.surfaceWaterDataAvailable = surfaceWaterDataAvailable;
            this.surfaceWaterPixelKnown = surfaceWaterPixelKnown;
        }

        boolean inBounds() {
            return inBounds;
        }

        int terrainY() {
            return terrainY;
        }

        boolean ocean() {
            return ocean;
        }

        boolean rawSurfaceWater() {
            return rawSurfaceWater;
        }

        boolean seasonalWater() {
            return seasonalWater;
        }

        boolean surfaceWaterDataAvailable() {
            return surfaceWaterDataAvailable;
        }

        boolean surfaceWaterPixelKnown() {
            return surfaceWaterPixelKnown;
        }

        EarthSamplingResult.TerrainProbe toProbe() {
            return new EarthSamplingResult.TerrainProbe(
                    inBounds,
                    terrainY,
                    ocean,
                    rawSurfaceWater,
                    surfaceWaterDataAvailable,
                    surfaceWaterPixelKnown);
        }
    }

    public static final class LocalTileCaches {
        private final Map<TileKey, TerrariumTile> primaryTerrainTiles;
        private final Map<SourceTileKey, TerrariumTile> sourceTerrainTiles;
        private final Map<TileKey, EcoregionTile> ecoregionTiles;
        private final Map<TileKey, SurfaceWaterTileLookup> surfaceWaterTiles;
        private final OceanBathymetryRecovery.RecoverySampleCache recoverySampleCache;

        private final TileProjection.MutablePoint terrainPoint = new TileProjection.MutablePoint();
        private final TileProjection.MutablePoint landBoundaryPoint =
                new TileProjection.MutablePoint();
        private final TileProjection.MutablePoint ecoregionPoint =
                new TileProjection.MutablePoint();
        private final TileProjection.MutablePoint surfaceWaterPoint =
                new TileProjection.MutablePoint();

        private LocalTileCaches(int maxEntriesPerLayer) {
            this.primaryTerrainTiles = newLruTileMap(maxEntriesPerLayer);
            this.sourceTerrainTiles = newLruTileMap(maxEntriesPerLayer);
            this.ecoregionTiles = newLruTileMap(maxEntriesPerLayer);
            this.surfaceWaterTiles = newLruTileMap(maxEntriesPerLayer);
            this.recoverySampleCache =
                    new OceanBathymetryRecovery.RecoverySampleCache(maxEntriesPerLayer * 16);
        }

        public static LocalTileCaches hotPathCaches() {
            return hotPathCaches(
                    TerrariumRuntimeConfig.DEFAULT_SAMPLING_CONFIG.biomeLocalCacheEntries());
        }

        public static LocalTileCaches hotPathCaches(int maxEntriesPerLayer) {
            return new LocalTileCaches(maxEntriesPerLayer);
        }

        public void clear() {
            primaryTerrainTiles.clear();
            sourceTerrainTiles.clear();
            ecoregionTiles.clear();
            surfaceWaterTiles.clear();
            recoverySampleCache.clear();
        }

        TileProjection.MutablePoint terrainPoint() {
            return terrainPoint;
        }

        TileProjection.MutablePoint ecoregionPoint() {
            return ecoregionPoint;
        }

        TileProjection.MutablePoint surfaceWaterPoint() {
            return surfaceWaterPoint;
        }

        void resetTransientRecoveryCache() {
            recoverySampleCache.clear();
        }

        OceanBathymetryRecovery.RecoverySampleCache recoverySampleCache() {
            return recoverySampleCache;
        }

        int totalEntries() {
            return primaryTerrainTiles.size()
                    + sourceTerrainTiles.size()
                    + ecoregionTiles.size()
                    + surfaceWaterTiles.size()
                    + recoverySampleCache.size();
        }

        private static <K, V> Map<K, V> newLruTileMap(int maxEntries) {
            int boundedMaxEntries = Math.max(1, maxEntries);
            return new LinkedHashMap<>(16, 0.75f, true) {
                @Override
                protected boolean removeEldestEntry(Map.Entry<K, V> eldest) {
                    return size() > boundedMaxEntries;
                }
            };
        }
    }

    private record SourceTileKey(int sourceZoom, TileKey tileKey) {}

    private static final class ChunkCacheState {
        private LocalTileCaches caches =
                new LocalTileCaches(
                        TerrariumRuntimeConfig.DEFAULT_SAMPLING_CONFIG.chunkLocalCacheEntries());
        private int maxEntriesPerLayer =
                TerrariumRuntimeConfig.DEFAULT_SAMPLING_CONFIG.chunkLocalCacheEntries();
        private long runtimeGeneration = Long.MIN_VALUE;
        private long lastAccessNanos = Long.MIN_VALUE;
        private SourceInputObservation.Observer observer;

        private LocalTileCaches caches() {
            return caches;
        }

        private int maxEntriesPerLayer() {
            return maxEntriesPerLayer;
        }

        private void recreateCaches(int maxEntriesPerLayer) {
            this.maxEntriesPerLayer = Math.max(1, maxEntriesPerLayer);
            this.caches = new LocalTileCaches(this.maxEntriesPerLayer);
        }

        private long runtimeGeneration() {
            return runtimeGeneration;
        }

        private void setRuntimeGeneration(long runtimeGeneration) {
            this.runtimeGeneration = runtimeGeneration;
        }

        private long lastAccessNanos() {
            return lastAccessNanos;
        }

        private void setLastAccessNanos(long lastAccessNanos) {
            this.lastAccessNanos = lastAccessNanos;
        }
    }

    private static boolean isIdleExpired(long lastAccessNanos, int idleSeconds, long nowNanos) {
        if (idleSeconds <= 0 || lastAccessNanos == Long.MIN_VALUE) {
            return false;
        }
        long idleNanos = java.util.concurrent.TimeUnit.SECONDS.toNanos(idleSeconds);
        return nowNanos - lastAccessNanos >= idleNanos;
    }
}
