package com.github.intplex.earth.terrain;

import com.github.intplex.TerrariumExpanded;

import net.minecraft.core.BlockPos;
import net.minecraft.core.Direction;
import net.minecraft.core.registries.Registries;
import net.minecraft.resources.ResourceKey;
import net.minecraft.world.level.block.Block;
import net.minecraft.world.level.block.Blocks;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.level.chunk.ChunkAccess;
import net.minecraft.world.level.chunk.ImposterProtoChunk;
import net.minecraft.world.level.chunk.ProtoChunk;
import net.minecraft.world.level.chunk.status.ChunkStatus;
import net.minecraft.world.level.levelgen.Heightmap;
import net.minecraft.world.level.levelgen.NoiseBasedChunkGenerator;
import net.minecraft.world.level.levelgen.NoiseGeneratorSettings;
import net.minecraft.world.level.material.Fluids;

import java.util.Objects;
import java.util.function.BiFunction;
import java.util.function.BiPredicate;
import java.util.function.IntBinaryOperator;

public final class InlandWaterChunkPostProcessor {
    static final int NO_SURFACE_WATER = MappedWaterPolicy.NO_SURFACE_WATER;
    private static final BlockState WATER = Blocks.WATER.defaultBlockState();
    private static final BlockState AIR = Blocks.AIR.defaultBlockState();
    private static final int[] NEIGHBOR_X = {0, -1, 1, 0, 0};
    private static final int[] NEIGHBOR_Y = {-1, 0, 0, 0, 0};
    private static final int[] NEIGHBOR_Z = {0, 0, 0, -1, 1};
    static final ResourceKey<NoiseGeneratorSettings> EARTH_NOISE_SETTINGS =
            ResourceKey.create(Registries.NOISE_SETTINGS, TerrariumExpanded.id("earth_overworld"));

    private InlandWaterChunkPostProcessor() {}

    public static boolean shouldProcess(NoiseBasedChunkGenerator generator) {
        boolean enabled = TerrainService.inlandWaterEnabled();
        return MappedWaterPolicy.inlandWaterPlacementEnabled(
                enabled, enabled && generator.stable(EARTH_NOISE_SETTINGS));
    }

    /** Keep complete-lake cave openings dry through both NOISE and CARVERS. */
    public static void fillChunkBeforeFeatures(ChunkAccess chunkAccess) {
        TerrainChunkView view = terrainView(chunkAccess);
        fillChunkBeforeFeatures(
                chunkAccess,
                view::mappedInlandWaterY,
                view::effectiveSolidTopY,
                view::inlandWaterInteriorAt,
                view::waterBodyKind);
    }

    static int fillChunkBeforeFeatures(
            ChunkAccess chunkAccess,
            IntBinaryOperator waterSurfaceAt,
            IntBinaryOperator solidTopAt,
            BiPredicate<Integer, Integer> interiorAt,
            BiFunction<Integer, Integer, WaterBodyKind> waterKindAt) {
        Objects.requireNonNull(interiorAt, "interiorAt");
        Objects.requireNonNull(waterKindAt, "waterKindAt");
        BiPredicate<Integer, Integer> earlyInteriorAt =
                (x, z) -> {
                    boolean supportedInterior = interiorAt.test(x, z);
                    if (!supportedInterior) {
                        return false;
                    }
                    WaterBodyKind kind =
                            Objects.requireNonNull(waterKindAt.apply(x, z), "water kind");
                    boolean completeLake = kind == WaterBodyKind.LAKE;
                    return !completeLake;
                };
        return fillChunk(chunkAccess, waterSurfaceAt, solidTopAt, earlyInteriorAt);
    }

    /** Infill certified lake caves after nearby decoration, before light calculation. */
    public static void infillCompleteLakeCavesBeforeLighting(ChunkAccess chunkAccess) {
        if (!isFreshChunkBeforeLighting(chunkAccess) || !TerrainService.waterInfillEnabled()) {
            return;
        }
        TerrainChunkView view = terrainView(chunkAccess);
        infillCompleteLakeCavesBeforeLighting(
                chunkAccess,
                true,
                view::mappedInlandWaterY,
                view::effectiveSolidTopY,
                view::inlandWaterInteriorAt,
                view::waterBodyKind);
    }

    static int infillCompleteLakeCavesBeforeLighting(
            ChunkAccess chunkAccess,
            boolean enabled,
            IntBinaryOperator waterSurfaceAt,
            IntBinaryOperator solidTopAt,
            BiPredicate<Integer, Integer> interiorAt,
            BiFunction<Integer, Integer, WaterBodyKind> waterKindAt) {
        if (!enabled || !isFreshChunkBeforeLighting(chunkAccess)) {
            return 0;
        }
        Objects.requireNonNull(waterSurfaceAt, "waterSurfaceAt");
        Objects.requireNonNull(solidTopAt, "solidTopAt");
        Objects.requireNonNull(interiorAt, "interiorAt");
        Objects.requireNonNull(waterKindAt, "waterKindAt");
        IntBinaryOperator completeLakeWaterAt =
                (x, z) -> {
                    boolean supportedInterior = interiorAt.test(x, z);
                    if (!supportedInterior) {
                        return NO_SURFACE_WATER;
                    }
                    WaterBodyKind kind =
                            Objects.requireNonNull(waterKindAt.apply(x, z), "water kind");
                    boolean completeLake = kind == WaterBodyKind.LAKE;
                    return completeLake ? waterSurfaceAt.applyAsInt(x, z) : NO_SURFACE_WATER;
                };
        int changedBlocks = fillChunk(chunkAccess, completeLakeWaterAt, solidTopAt, interiorAt);
        scheduleFluidUpdates(chunkAccess, completeLakeWaterAt, solidTopAt, interiorAt);
        return changedBlocks;
    }

    private static boolean isFreshChunkBeforeLighting(ChunkAccess chunkAccess) {
        Objects.requireNonNull(chunkAccess, "chunkAccess");
        boolean generatedProtoChunk = chunkAccess instanceof ProtoChunk;
        boolean loadedChunkWrapper = chunkAccess instanceof ImposterProtoChunk;
        if (!generatedProtoChunk || loadedChunkWrapper) {
            return false;
        }
        return chunkAccess.getPersistedStatus() == ChunkStatus.INITIALIZE_LIGHT;
    }

    static int fillChunk(
            ChunkAccess chunkAccess,
            IntBinaryOperator waterSurfaceAt,
            IntBinaryOperator solidTopAt) {
        return fillChunk(chunkAccess, waterSurfaceAt, solidTopAt, (x, z) -> false);
    }

    /** Preserves submerged interiors while exposed inland bed breaches remain open. */
    static int fillChunk(
            ChunkAccess chunkAccess,
            IntBinaryOperator waterSurfaceAt,
            IntBinaryOperator solidTopAt,
            BiPredicate<Integer, Integer> interiorAt) {
        Objects.requireNonNull(chunkAccess, "chunkAccess");
        Objects.requireNonNull(waterSurfaceAt, "waterSurfaceAt");
        Objects.requireNonNull(solidTopAt, "solidTopAt");
        Objects.requireNonNull(interiorAt, "interiorAt");
        int minY = chunkAccess.getMinBuildHeight();
        int maxY = chunkAccess.getMaxBuildHeight();
        int chunkMinX = chunkAccess.getPos().getMinBlockX();
        int chunkMinZ = chunkAccess.getPos().getMinBlockZ();
        BlockPos.MutableBlockPos mutablePos = new BlockPos.MutableBlockPos();
        Heightmap worldSurfaceHeightmap =
                chunkAccess.getOrCreateHeightmapUnprimed(Heightmap.Types.WORLD_SURFACE_WG);
        Heightmap oceanFloorHeightmap =
                chunkAccess.getOrCreateHeightmapUnprimed(Heightmap.Types.OCEAN_FLOOR_WG);
        int changedBlocks = 0;

        for (int localX = 0; localX < 16; localX++) {
            int blockX = chunkMinX + localX;
            for (int localZ = 0; localZ < 16; localZ++) {
                int blockZ = chunkMinZ + localZ;
                int waterSurfaceY = waterSurfaceAt.applyAsInt(blockX, blockZ);
                if (waterSurfaceY < minY || waterSurfaceY >= maxY) {
                    continue;
                }

                int solidTopY = solidTopAt.applyAsInt(blockX, blockZ);
                if (!MappedWaterPolicy.hasInlandWaterBand(solidTopY, waterSurfaceY, minY, maxY)) {
                    continue;
                }
                boolean interior = interiorAt.test(blockX, blockZ);
                mutablePos.set(blockX, solidTopY, blockZ);
                boolean closedBed =
                        Block.isFaceFull(
                                chunkAccess
                                        .getBlockState(mutablePos)
                                        .getCollisionShape(chunkAccess, mutablePos),
                                Direction.UP);
                int startY = Math.max(minY, solidTopY + 1);
                for (int y = startY; y <= waterSurfaceY; y++) {
                    mutablePos.set(blockX, y, blockZ);
                    BlockState currentState = chunkAccess.getBlockState(mutablePos);
                    BlockState replacement;
                    if (closedBed || interior) {
                        if (!currentState.isAir() && !currentState.is(Blocks.WATER)) {
                            continue;
                        }
                        replacement = WATER;
                    } else {
                        // A later AIR carver may have opened an exposed shore
                        // bed. Drain only its artificial ordinary-water band.
                        if (!currentState.is(Blocks.WATER)) {
                            continue;
                        }
                        replacement = AIR;
                    }
                    if (currentState.equals(replacement)) {
                        continue;
                    }
                    chunkAccess.setBlockState(mutablePos, replacement, false);
                    worldSurfaceHeightmap.update(localX, y, localZ, replacement);
                    oceanFloorHeightmap.update(localX, y, localZ, replacement);
                    changedBlocks++;
                }
                if (interior && !closedBed) {
                    // The source certificate protects a submerged column, not
                    // neighboring dry land. Follow only its actual vertical
                    // opening, stopping at the first solid or other fluid.
                    for (int y = solidTopY; y >= minY; y--) {
                        mutablePos.set(blockX, y, blockZ);
                        BlockState currentState = chunkAccess.getBlockState(mutablePos);
                        if (!currentState.isAir()
                                && !hasPassableWater(currentState, chunkAccess, mutablePos)) {
                            break;
                        }
                        if ((!currentState.isAir() && !currentState.is(Blocks.WATER))
                                || currentState.equals(WATER)) {
                            continue;
                        }
                        chunkAccess.setBlockState(mutablePos, WATER, false);
                        worldSurfaceHeightmap.update(localX, y, localZ, WATER);
                        oceanFloorHeightmap.update(localX, y, localZ, WATER);
                        changedBlocks++;
                    }
                }
            }
        }
        return changedBlocks;
    }

    /** Optional CARVERS-only repair; restore the bed voxel, never its drained upper band. */
    public static void infillShallowBedsAfterCarvers(ChunkAccess chunkAccess) {
        if (!TerrainService.waterInfillEnabled()) {
            return;
        }
        TerrainChunkView view = terrainView(chunkAccess);
        infillShallowBedsAfterCarvers(
                chunkAccess,
                true,
                view::mappedInlandWaterY,
                view::effectiveSolidTopY,
                TerrainService::hasRawShallowWaterSupportAtXZ);
    }

    static int infillShallowBedsAfterCarvers(
            ChunkAccess chunkAccess,
            boolean enabled,
            IntBinaryOperator waterSurfaceAt,
            IntBinaryOperator solidTopAt,
            RawWaterHeadSupport rawWaterSupportAt) {
        if (!enabled) {
            return 0;
        }
        Objects.requireNonNull(chunkAccess, "chunkAccess");
        Objects.requireNonNull(waterSurfaceAt, "waterSurfaceAt");
        Objects.requireNonNull(solidTopAt, "solidTopAt");
        Objects.requireNonNull(rawWaterSupportAt, "rawWaterSupportAt");
        int minY = chunkAccess.getMinBuildHeight();
        int maxY = chunkAccess.getMaxBuildHeight();
        int chunkMinX = chunkAccess.getPos().getMinBlockX();
        int chunkMinZ = chunkAccess.getPos().getMinBlockZ();
        BlockPos.MutableBlockPos pos = new BlockPos.MutableBlockPos();
        Heightmap worldSurfaceHeightmap =
                chunkAccess.getOrCreateHeightmapUnprimed(Heightmap.Types.WORLD_SURFACE_WG);
        Heightmap oceanFloorHeightmap =
                chunkAccess.getOrCreateHeightmapUnprimed(Heightmap.Types.OCEAN_FLOOR_WG);
        int changedBlocks = 0;
        for (int localX = 0; localX < 16; localX++) {
            int blockX = chunkMinX + localX;
            for (int localZ = 0; localZ < 16; localZ++) {
                int blockZ = chunkMinZ + localZ;
                int waterSurfaceY = waterSurfaceAt.applyAsInt(blockX, blockZ);
                if (waterSurfaceY < minY || waterSurfaceY >= maxY) {
                    continue;
                }
                int bedY = solidTopAt.applyAsInt(blockX, blockZ);
                boolean bedAndFloorInBuildRange = bedY > minY && bedY < maxY;
                boolean bedBelowWaterSurface = bedY < waterSurfaceY;
                if (!bedAndFloorInBuildRange || !bedBelowWaterSurface) {
                    continue;
                }
                pos.set(blockX, bedY, blockZ);
                BlockState missingBed = chunkAccess.getBlockState(pos);
                boolean replaceableBed = missingBed.isAir() || missingBed.is(Blocks.WATER);
                boolean bedNeedsSourceWater = replaceableBed && !missingBed.equals(WATER);
                if (!bedNeedsSourceWater) {
                    continue;
                }
                pos.set(blockX, bedY - 1, blockZ);
                BlockState floor = chunkAccess.getBlockState(pos);
                boolean drySolidFloor =
                        floor.getFluidState().isEmpty()
                                && floor.isCollisionShapeFullBlock(chunkAccess, pos);
                if (!drySolidFloor) {
                    continue;
                }
                if (!rawWaterSupportAt.test(blockX, blockZ, waterSurfaceY)) {
                    continue;
                }
                // Raw mapped-water support does not prove lateral
                // containment. Restore exactly one supported voxel and let
                // ordinary fluid ticks decide whether upper water can return.
                pos.set(blockX, bedY, blockZ);
                chunkAccess.setBlockState(pos, WATER, false);
                worldSurfaceHeightmap.update(localX, bedY, localZ, WATER);
                oceanFloorHeightmap.update(localX, bedY, localZ, WATER);
                chunkAccess.markPosForPostprocessing(pos);
                changedBlocks++;
            }
        }
        return changedBlocks;
    }

    @FunctionalInterface
    interface RawWaterHeadSupport {
        boolean test(int blockX, int blockZ, int waterSurfaceY);
    }

    public static void scheduleFluidUpdates(ChunkAccess chunkAccess) {
        TerrainChunkView view = terrainView(chunkAccess);
        scheduleFluidUpdates(
                chunkAccess,
                view::mappedInlandWaterY,
                view::effectiveSolidTopY,
                view::inlandWaterInteriorAt);
    }

    /** Schedules retained lake rims after every owned band has been filled/drained. */
    static int scheduleFluidUpdates(
            ChunkAccess chunkAccess,
            IntBinaryOperator waterSurfaceAt,
            IntBinaryOperator solidTopAt) {
        return scheduleFluidUpdates(chunkAccess, waterSurfaceAt, solidTopAt, (x, z) -> false);
    }

    static int scheduleFluidUpdates(
            ChunkAccess chunkAccess,
            IntBinaryOperator waterSurfaceAt,
            IntBinaryOperator solidTopAt,
            BiPredicate<Integer, Integer> interiorAt) {
        Objects.requireNonNull(chunkAccess, "chunkAccess");
        Objects.requireNonNull(waterSurfaceAt, "waterSurfaceAt");
        Objects.requireNonNull(solidTopAt, "solidTopAt");
        Objects.requireNonNull(interiorAt, "interiorAt");
        int minY = chunkAccess.getMinBuildHeight();
        int maxY = chunkAccess.getMaxBuildHeight();
        int chunkMinX = chunkAccess.getPos().getMinBlockX();
        int chunkMinZ = chunkAccess.getPos().getMinBlockZ();
        BlockPos.MutableBlockPos mutablePos = new BlockPos.MutableBlockPos();
        int scheduledUpdates = 0;

        for (int localX = 0; localX < 16; localX++) {
            int blockX = chunkMinX + localX;
            for (int localZ = 0; localZ < 16; localZ++) {
                int blockZ = chunkMinZ + localZ;
                int surfaceY = waterSurfaceAt.applyAsInt(blockX, blockZ);
                if (surfaceY < minY || surfaceY >= maxY) {
                    continue;
                }
                int solidTopY = solidTopAt.applyAsInt(blockX, blockZ);
                if (!MappedWaterPolicy.hasInlandWaterBand(solidTopY, surfaceY, minY, maxY)) {
                    continue;
                }
                int startY = solidTopY + 1;
                if (interiorAt.test(blockX, blockZ)) {
                    // The fill phase never schedules updates. Once every owned
                    // column is settled, include its new underwater shaft so
                    // exposed deep faces also receive normal fluid updates.
                    for (int y = solidTopY; y >= minY; y--) {
                        mutablePos.set(blockX, y, blockZ);
                        if (!hasPassableWater(
                                chunkAccess.getBlockState(mutablePos), chunkAccess, mutablePos)) {
                            break;
                        }
                        startY = y;
                    }
                }
                for (int y = startY; y <= surfaceY; y++) {
                    mutablePos.set(blockX, y, blockZ);
                    BlockState currentState = chunkAccess.getBlockState(mutablePos);
                    if (!currentState.is(Blocks.WATER)
                            || !currentState.getFluidState().isSource()) {
                        continue;
                    }
                    // Neighbor CARVERS data is not guaranteed. Its mapped lake
                    // band may also have drained, so schedule owned edges
                    // conservatively. A corner still receives only one mark.
                    boolean exposed = localX == 0 || localX == 15 || localZ == 0 || localZ == 15;
                    if (!exposed) {
                        for (int direction = 0; direction < NEIGHBOR_X.length; direction++) {
                            int neighborY = y + NEIGHBOR_Y[direction];
                            if (neighborY < minY) {
                                continue;
                            }
                            mutablePos.set(
                                    blockX + NEIGHBOR_X[direction],
                                    neighborY,
                                    blockZ + NEIGHBOR_Z[direction]);
                            BlockState neighborState = chunkAccess.getBlockState(mutablePos);
                            if (neighborState.isAir()
                                    || (!neighborState.getFluidState().isEmpty()
                                            && !neighborState
                                                    .getFluidState()
                                                    .getType()
                                                    .isSame(Fluids.WATER))) {
                                exposed = true;
                                break;
                            }
                        }
                    }
                    // UP-only exposure is the ordinary surface of a flat lake.
                    if (exposed) {
                        mutablePos.set(blockX, y, blockZ);
                        chunkAccess.markPosForPostprocessing(mutablePos);
                        scheduledUpdates++;
                    }
                }
            }
        }
        return scheduledUpdates;
    }

    private static boolean hasPassableWater(
            BlockState state, ChunkAccess chunkAccess, BlockPos pos) {
        return state.is(Blocks.WATER)
                || (!state.getFluidState().isEmpty()
                        && state.getFluidState().getType().isSame(Fluids.WATER)
                        && state.getCollisionShape(chunkAccess, pos).isEmpty());
    }

    private static TerrainChunkView terrainView(ChunkAccess chunk) {
        return TerrainService.chunkViewAt(
                chunk.getPos().getMinBlockX(), chunk.getPos().getMinBlockZ());
    }
}
