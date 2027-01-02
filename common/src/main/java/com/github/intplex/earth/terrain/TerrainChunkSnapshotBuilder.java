package com.github.intplex.earth.terrain;

import com.github.intplex.earth.EarthGenConfig;

import java.util.Arrays;

final class TerrainChunkSnapshotBuilder {
    private static final int LEGACY_MARGIN = TerrainMetricsKernel.RELIEF_RADIUS_BLOCKS;
    // Metrics need complete component/median observations, whose inputs also
    // need the legacy cleanup's one-block neighborhood.
    private static final int REFINED_MARGIN =
            LEGACY_MARGIN + TerrainComponentRefinement.OBSERVATION_RADIUS + 1;
    private static final ThreadLocal<ScratchBuffers> SCRATCH_BUFFERS =
            ThreadLocal.withInitial(() -> new ScratchBuffers(LEGACY_MARGIN));
    private static final ThreadLocal<ScratchBuffers> REFINED_SCRATCH_BUFFERS =
            ThreadLocal.withInitial(() -> new ScratchBuffers(REFINED_MARGIN));

    private TerrainChunkSnapshotBuilder() {}

    static TerrainChunkSnapshot build(
            int chunkMinX,
            int chunkMinZ,
            TerrainService.RuntimeState runtimeState,
            EarthRuntimeContext context) {
        int chunkCellCount = TerrainService.CHUNK_WIDTH * TerrainService.CHUNK_WIDTH;
        int chunkBitWords = (chunkCellCount + Long.SIZE - 1) / Long.SIZE;

        long[] inBoundsBits = new long[chunkBitWords];
        long[] sourceWaterDataAvailableBits = new long[chunkBitWords];
        long[] sourceWaterPixelKnownBits = new long[chunkBitWords];
        short[] rawTerrainY = new short[chunkCellCount];
        short[] effectiveSolidTopY = new short[chunkCellCount];
        short[] waterSurfaceY = new short[chunkCellCount];
        long[] oceanMaskBits = new long[chunkBitWords];
        long[] inlandMaskBits = new long[chunkBitWords];
        long[] inlandWaterInteriorBits = new long[chunkBitWords];
        byte[] waterKindOrdinals = new byte[chunkCellCount];
        float[] continentalness = new float[chunkCellCount];
        float[] erosion = new float[chunkCellCount];
        float[] weirdness = new float[chunkCellCount];

        boolean refineColumns =
                EarthGenerationProfile.TERRAIN_FIXES_ISOLATED_COLUMNS.equals(
                        context.profile().terrainFixes());
        ScratchBuffers scratch =
                refineColumns ? REFINED_SCRATCH_BUFFERS.get() : SCRATCH_BUFFERS.get();
        int margin = scratch.margin;
        int stride = scratch.stride;
        boolean[] sampleInBounds = scratch.sampleInBounds;
        int[] sampleTerrainY = scratch.sampleTerrainY;
        boolean[] sampleOceanMask = scratch.sampleOceanMask;
        boolean[] sampleRawWaterMask = scratch.sampleRawWaterMask;
        boolean[] sampleWaterDataAvailable = scratch.sampleWaterDataAvailable;
        boolean[] sampleWaterPixelKnown = scratch.sampleWaterPixelKnown;
        EarthSamplingFacade.MutableTerrainProbe sampleProbe = scratch.sampleProbe;

        EarthSamplingFacade.LocalTileCaches tileCaches = EarthSamplingFacade.chunkLocalCaches();
        tileCaches.resetTransientRecoveryCache();

        boolean waterDataComplete = true;
        for (int sampleX = 0; sampleX < stride; sampleX++) {
            int blockX = chunkMinX + sampleX - margin;
            for (int sampleZ = 0; sampleZ < stride; sampleZ++) {
                int blockZ = chunkMinZ + sampleZ - margin;
                int sampleIndex = sampleIndex(sampleX, sampleZ, stride);
                EarthSamplingFacade.sampleTerrainInto(
                        context, blockX, blockZ, tileCaches, sampleProbe);
                sampleInBounds[sampleIndex] = sampleProbe.inBounds();
                sampleTerrainY[sampleIndex] = sampleProbe.terrainY();
                sampleOceanMask[sampleIndex] = sampleProbe.ocean();
                sampleRawWaterMask[sampleIndex] = sampleProbe.rawSurfaceWater();
                if (refineColumns) {
                    // Terrain repair uses the original seasonality gate, including faint shore
                    // pixels.
                    scratch.sampleSeasonalWater[sampleIndex] = sampleProbe.seasonalWater();
                }
                sampleWaterDataAvailable[sampleIndex] = sampleProbe.surfaceWaterDataAvailable();
                sampleWaterPixelKnown[sampleIndex] = sampleProbe.surfaceWaterPixelKnown();
                boolean sampleNeedsWaterData =
                        sampleProbe.inBounds() && runtimeState.inlandWaterSettings().enabled();
                boolean missingRequiredWaterData =
                        sampleNeedsWaterData && !sampleProbe.surfaceWaterDataAvailable();
                if (missingRequiredWaterData) {
                    waterDataComplete = false;
                }
            }
        }

        // Use the raw mapped heads before terrain spike suppression or lake
        // coherence changes. The existing margin supplies every observation;
        // certifying water interiors performs no extra source queries.
        if (waterDataComplete && runtimeState.inlandWaterSettings().enabled()) {
            for (int localX = 0; localX < TerrainService.CHUNK_WIDTH; localX++) {
                for (int localZ = 0; localZ < TerrainService.CHUNK_WIDTH; localZ++) {
                    boolean interior =
                            InlandWaterAnalysis.isInlandWaterInteriorFlat(
                                    sampleInBounds,
                                    sampleWaterDataAvailable,
                                    sampleTerrainY,
                                    sampleOceanMask,
                                    sampleRawWaterMask,
                                    stride,
                                    localX + margin,
                                    localZ + margin);
                    TerrainChunkSnapshot.setBit(
                            inlandWaterInteriorBits, localIndex(localX, localZ), interior);
                }
            }
        }

        boolean[] rawOceanMask = refineColumns ? sampleOceanMask.clone() : sampleOceanMask;
        TerrainMetricsKernel.suppressIsolatedSpikes(sampleInBounds, sampleTerrainY, stride, stride);
        if (refineColumns) {
            // The old cleanup always runs first. Read its complete immutable
            // result so neither clipping nor ocean repair cascades by scan order.
            int[] legacyTerrainY = sampleTerrainY.clone();
            for (int sampleX = 0; sampleX < stride; sampleX++) {
                for (int sampleZ = 0; sampleZ < stride; sampleZ++) {
                    int index = sampleIndex(sampleX, sampleZ, stride);
                    TerrainColumnRefinement.Column current =
                            new TerrainColumnRefinement.Column(
                                    legacyTerrainY[index], rawOceanMask[index]);
                    TerrainColumnRefinement.Column refined =
                            TerrainColumnRefinement.refine(
                                            sampleInBounds,
                                            legacyTerrainY,
                                            rawOceanMask,
                                            sampleWaterPixelKnown,
                                            scratch.sampleSeasonalWater,
                                            stride,
                                            sampleX,
                                            sampleZ,
                                            current,
                                            true,
                                            context.profile().seaLevel(),
                                            EarthGenConfig.MIN_Y,
                                            EarthGenConfig.ABSOLUTE_MAX_TERRAIN_Y + 1)
                                    .column();
                    sampleTerrainY[index] = refined.terrainY();
                    sampleOceanMask[index] = refined.ocean();
                }
            }
        }

        InlandWaterAnalysis.FlatResult waterResult =
                runtimeState.inlandWaterSettings().enabled() && !waterDataComplete
                        ? noInlandWaterResultFlat(sampleInBounds, sampleTerrainY, scratch)
                        : InlandWaterAnalysis.analyzeFlat(
                                sampleInBounds,
                                sampleTerrainY,
                                sampleOceanMask,
                                sampleRawWaterMask,
                                runtimeState.inlandWaterSettings(),
                                stride,
                                0,
                                0,
                                stride,
                                stride);

        InlandLakeResolver.SourceSampler lakeSampler =
                (x, z) -> EarthSamplingFacade.sampleTerrain(context, x, z, tileCaches);
        InlandWaterSettings waterSettings = runtimeState.inlandWaterSettings();
        boolean waterAnalysisEnabled = waterDataComplete && waterSettings.enabled();
        boolean refineWater =
                waterAnalysisEnabled
                        && (waterSettings.waterSuppression() || waterSettings.waterInfill());
        boolean preserveInitialWaterBeds = refineWater && waterSettings.waterSuppression();
        int[] initialWaterBeds =
                preserveInitialWaterBeds ? waterResult.effectiveSolidTopY().clone() : null;

        for (int localX = 0; localX < TerrainService.CHUNK_WIDTH; localX++) {
            int centerSampleX = localX + margin;
            for (int localZ = 0; localZ < TerrainService.CHUNK_WIDTH; localZ++) {
                int centerSampleZ = localZ + margin;
                int centerSampleIndex = sampleIndex(centerSampleX, centerSampleZ, stride);
                int localIndex = localIndex(localX, localZ);

                boolean centerInBounds = sampleInBounds[centerSampleIndex];
                int centerY = sampleTerrainY[centerSampleIndex];
                boolean completeLakeInteriorSupported = false;

                if (waterResult.inlandMask()[centerSampleIndex]) {
                    InlandLakeResolver.Decision lake =
                            runtimeState
                                    .inlandLakeResolver()
                                    .resolve(chunkMinX + localX, chunkMinZ + localZ, lakeSampler);
                    if (lake.kind() == WaterBodyKind.LAKE) {
                        waterResult.waterKind()[centerSampleIndex] = WaterBodyKind.LAKE;
                        waterResult.waterSurfaceY()[centerSampleIndex] = lake.surfaceY();
                        waterResult.effectiveSolidTopY()[centerSampleIndex] =
                                Math.min(
                                        waterResult.effectiveSolidTopY()[centerSampleIndex],
                                        lake.surfaceY() - 1);
                        completeLakeInteriorSupported =
                                waterSettings.waterInfill()
                                        && lake.supportsSubmersionAt(
                                                chunkMinX + localX, chunkMinZ + localZ);
                    }
                }

                if (refineWater) {
                    InlandWaterRefinement.Column current =
                            new InlandWaterRefinement.Column(
                                    waterResult.waterKind()[centerSampleIndex],
                                    centerY,
                                    waterResult.waterSurfaceY()[centerSampleIndex],
                                    waterResult.effectiveSolidTopY()[centerSampleIndex]);
                    InlandWaterRefinement.Result decision =
                            InlandWaterRefinement.refine(
                                    sampleInBounds,
                                    sampleWaterDataAvailable,
                                    sampleWaterPixelKnown,
                                    sampleTerrainY,
                                    rawOceanMask,
                                    sampleRawWaterMask,
                                    stride,
                                    centerSampleX,
                                    centerSampleZ,
                                    current,
                                    waterSettings.waterSuppression(),
                                    waterSettings.waterInfill(),
                                    EarthGenConfig.MIN_Y,
                                    EarthGenConfig.ABSOLUTE_MAX_TERRAIN_Y + 1);
                    InlandWaterRefinement.Column refined = decision.column();
                    if (decision.change() == InlandWaterRefinement.Change.WATER_INFILLED) {
                        // The full raw-wet ring belongs to one four-connected
                        // component. Consult a raw member, never a chunk snapshot.
                        InlandLakeResolver.Decision sharedLake =
                                runtimeState
                                        .inlandLakeResolver()
                                        .resolve(
                                                chunkMinX + localX - 1,
                                                chunkMinZ + localZ,
                                                lakeSampler);
                        if (sharedLake.kind() == WaterBodyKind.LAKE) {
                            refined =
                                    sharedLake.surfaceY() == refined.surfaceY()
                                            ? new InlandWaterRefinement.Column(
                                                    WaterBodyKind.LAKE,
                                                    centerY,
                                                    refined.surfaceY(),
                                                    refined.solidTopY())
                                            : current;
                        }
                    }
                    // Read accepted geometry but unchanged source-water masks.
                    // Local decisions never become evidence for later columns.
                    refined =
                            InlandWaterPlateauRefinement.refine(
                                            sampleInBounds,
                                            sampleWaterDataAvailable,
                                            sampleWaterPixelKnown,
                                            sampleTerrainY,
                                            sampleOceanMask,
                                            sampleRawWaterMask,
                                            initialWaterBeds,
                                            stride,
                                            centerSampleX,
                                            centerSampleZ,
                                            refined,
                                            waterSettings.waterSuppression(),
                                            waterSettings.waterInfill(),
                                            EarthGenConfig.MIN_Y,
                                            EarthGenConfig.ABSOLUTE_MAX_TERRAIN_Y + 1)
                                    .column();
                    waterResult.inlandMask()[centerSampleIndex] = refined.water();
                    waterResult.waterKind()[centerSampleIndex] = refined.kind();
                    waterResult.waterSurfaceY()[centerSampleIndex] = refined.surfaceY();
                    waterResult.effectiveSolidTopY()[centerSampleIndex] = refined.solidTopY();
                }

                // Complete lakes need the stronger width-connected flat-core
                // certificate and the infill option. Narrow lobes and shore
                // openings retain cave priority. RIVER remains a fallback
                // label rather than geographic river identity.
                if (waterResult.waterKind()[centerSampleIndex] == WaterBodyKind.LAKE) {
                    TerrainChunkSnapshot.setBit(
                            inlandWaterInteriorBits, localIndex, completeLakeInteriorSupported);
                }

                TerrainChunkSnapshot.setBit(inBoundsBits, localIndex, centerInBounds);
                TerrainChunkSnapshot.setBit(
                        sourceWaterDataAvailableBits,
                        localIndex,
                        sampleWaterDataAvailable[centerSampleIndex]);
                TerrainChunkSnapshot.setBit(
                        sourceWaterPixelKnownBits,
                        localIndex,
                        sampleWaterPixelKnown[centerSampleIndex]);
                rawTerrainY[localIndex] = (short) (centerInBounds ? centerY : EarthGenConfig.MIN_Y);
                effectiveSolidTopY[localIndex] =
                        (short)
                                (centerInBounds
                                        ? waterResult.effectiveSolidTopY()[centerSampleIndex]
                                        : EarthGenConfig.MIN_Y);
                waterSurfaceY[localIndex] = (short) waterResult.waterSurfaceY()[centerSampleIndex];
                TerrainChunkSnapshot.setBit(
                        oceanMaskBits, localIndex, sampleOceanMask[centerSampleIndex]);
                TerrainChunkSnapshot.setBit(
                        inlandMaskBits, localIndex, waterResult.inlandMask()[centerSampleIndex]);
                waterKindOrdinals[localIndex] =
                        (byte) waterResult.waterKind()[centerSampleIndex].ordinal();

                if (!centerInBounds) {
                    continentalness[localIndex] = -1.0f;
                    erosion[localIndex] = -1.0f;
                    weirdness[localIndex] = 0.0f;
                    continue;
                }

                TerrainService.ColumnMetrics metrics =
                        TerrainMetricsKernel.computeMetricsAt(
                                centerSampleX,
                                centerSampleZ,
                                centerY,
                                sampleInBounds,
                                sampleTerrainY,
                                stride);
                continentalness[localIndex] = metrics.continentalness();
                erosion[localIndex] = metrics.erosion();
                weirdness[localIndex] = metrics.weirdness();
            }
        }

        return new TerrainChunkSnapshot(
                chunkMinX,
                chunkMinZ,
                inBoundsBits,
                rawTerrainY,
                effectiveSolidTopY,
                waterSurfaceY,
                oceanMaskBits,
                inlandMaskBits,
                inlandWaterInteriorBits,
                waterKindOrdinals,
                continentalness,
                erosion,
                weirdness,
                waterSettings.enabled(),
                waterDataComplete,
                sourceWaterDataAvailableBits,
                sourceWaterPixelKnownBits);
    }

    private static InlandWaterAnalysis.FlatResult noInlandWaterResultFlat(
            boolean[] inBounds, int[] terrainY, ScratchBuffers scratch) {
        int size = terrainY.length;
        boolean[] inlandMask = scratch.noInlandMask;
        WaterBodyKind[] waterKind = scratch.noInlandWaterKind;
        int[] waterSurfaceY = scratch.noInlandWaterSurfaceY;
        int[] effectiveSolidTopY = scratch.noInlandEffectiveSolidTopY;
        Arrays.fill(inlandMask, false);
        for (int i = 0; i < size; i++) {
            waterKind[i] = WaterBodyKind.NONE;
            waterSurfaceY[i] = EarthGenConfig.MIN_Y;
            effectiveSolidTopY[i] = inBounds[i] ? terrainY[i] : EarthGenConfig.MIN_Y;
        }
        return new InlandWaterAnalysis.FlatResult(
                inlandMask, waterKind, waterSurfaceY, effectiveSolidTopY, scratch.stride);
    }

    private static int sampleIndex(int x, int z, int stride) {
        return x * stride + z;
    }

    private static int localIndex(int x, int z) {
        return x * TerrainService.CHUNK_WIDTH + z;
    }

    private static final class ScratchBuffers {
        private final int margin;
        private final int stride;
        private final boolean[] sampleInBounds;
        private final int[] sampleTerrainY;
        private final boolean[] sampleOceanMask;
        private final boolean[] sampleRawWaterMask;
        private final boolean[] sampleSeasonalWater;
        private final boolean[] sampleWaterDataAvailable;
        private final boolean[] sampleWaterPixelKnown;
        private final boolean[] noInlandMask;
        private final WaterBodyKind[] noInlandWaterKind;
        private final int[] noInlandWaterSurfaceY;
        private final int[] noInlandEffectiveSolidTopY;
        private final EarthSamplingFacade.MutableTerrainProbe sampleProbe =
                new EarthSamplingFacade.MutableTerrainProbe();

        private ScratchBuffers(int margin) {
            this.margin = margin;
            stride = TerrainService.CHUNK_WIDTH + margin * 2;
            int size = stride * stride;
            sampleInBounds = new boolean[size];
            sampleTerrainY = new int[size];
            sampleOceanMask = new boolean[size];
            sampleRawWaterMask = new boolean[size];
            sampleSeasonalWater = margin == REFINED_MARGIN ? new boolean[size] : null;
            sampleWaterDataAvailable = new boolean[size];
            sampleWaterPixelKnown = new boolean[size];
            noInlandMask = new boolean[size];
            noInlandWaterKind = new WaterBodyKind[size];
            noInlandWaterSurfaceY = new int[size];
            noInlandEffectiveSolidTopY = new int[size];
        }
    }
}
