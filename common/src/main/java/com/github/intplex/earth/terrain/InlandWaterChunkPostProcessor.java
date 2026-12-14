package com.github.intplex.earth.terrain;

import com.github.intplex.TerrariumExpanded;
import java.util.Objects;
import java.util.function.BiPredicate;
import java.util.function.IntBinaryOperator;
import net.minecraft.core.BlockPos;
import net.minecraft.core.Direction;
import net.minecraft.core.registries.Registries;
import net.minecraft.resources.ResourceKey;
import net.minecraft.world.level.block.Block;
import net.minecraft.world.level.block.Blocks;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.level.chunk.ChunkAccess;
import net.minecraft.world.level.levelgen.Heightmap;
import net.minecraft.world.level.levelgen.NoiseBasedChunkGenerator;
import net.minecraft.world.level.levelgen.NoiseGeneratorSettings;
import net.minecraft.world.level.material.Fluids;

public final class InlandWaterChunkPostProcessor {
    static final int NO_SURFACE_WATER = Integer.MIN_VALUE;
    private static final BlockState WATER = Blocks.WATER.defaultBlockState();
    private static final BlockState AIR = Blocks.AIR.defaultBlockState();
    private static final int[] NEIGHBOR_X = {0, -1, 1, 0, 0};
    private static final int[] NEIGHBOR_Y = {-1, 0, 0, 0, 0};
    private static final int[] NEIGHBOR_Z = {0, 0, 0, -1, 1};
    static final ResourceKey<NoiseGeneratorSettings> EARTH_NOISE_SETTINGS = ResourceKey.create(
        Registries.NOISE_SETTINGS,
        TerrariumExpanded.id("earth_overworld")
    );

    private InlandWaterChunkPostProcessor() {
    }

    public static boolean shouldProcess(NoiseBasedChunkGenerator generator) {
        return TerrainService.inlandWaterEnabled() && generator.stable(EARTH_NOISE_SETTINGS);
    }

    public static void fillChunk(ChunkAccess chunkAccess) {
        fillChunk(
            chunkAccess,
            InlandWaterChunkPostProcessor::mappedWaterSurfaceAt,
            TerrainService::effectiveSolidTopYAtXZ,
            TerrainService::isInlandWaterInteriorAtXZ
        );
    }

    static int fillChunk(
        ChunkAccess chunkAccess,
        IntBinaryOperator waterSurfaceAt,
        IntBinaryOperator solidTopAt
    ) {
        return fillChunk(chunkAccess, waterSurfaceAt, solidTopAt, (x, z) -> false);
    }

    /** Preserves submerged interiors while exposed inland bed breaches remain open. */
    static int fillChunk(
        ChunkAccess chunkAccess,
        IntBinaryOperator waterSurfaceAt,
        IntBinaryOperator solidTopAt,
        BiPredicate<Integer, Integer> interiorAt
    ) {
        Objects.requireNonNull(chunkAccess, "chunkAccess");
        Objects.requireNonNull(waterSurfaceAt, "waterSurfaceAt");
        Objects.requireNonNull(solidTopAt, "solidTopAt");
        Objects.requireNonNull(interiorAt, "interiorAt");
        int minY = chunkAccess.getMinY();
        int maxY = chunkAccess.getMaxY() + 1;
        int chunkMinX = chunkAccess.getPos().getMinBlockX();
        int chunkMinZ = chunkAccess.getPos().getMinBlockZ();
        BlockPos.MutableBlockPos mutablePos = new BlockPos.MutableBlockPos();
        Heightmap worldSurfaceHeightmap = chunkAccess.getOrCreateHeightmapUnprimed(
            Heightmap.Types.WORLD_SURFACE_WG
        );
        Heightmap oceanFloorHeightmap = chunkAccess.getOrCreateHeightmapUnprimed(
            Heightmap.Types.OCEAN_FLOOR_WG
        );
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
                if (solidTopY < minY || solidTopY >= maxY || solidTopY >= waterSurfaceY) {
                    continue;
                }
                boolean interior = interiorAt.test(blockX, blockZ);
                mutablePos.set(blockX, solidTopY, blockZ);
                boolean closedBed = Block.isFaceFull(
                    chunkAccess.getBlockState(mutablePos).getCollisionShape(chunkAccess, mutablePos), Direction.UP
                );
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
                    chunkAccess.setBlockState(mutablePos, replacement, 0);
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
                        if (!currentState.isAir() && !hasPassableWater(currentState, chunkAccess, mutablePos)) {
                            break;
                        }
                        if ((!currentState.isAir() && !currentState.is(Blocks.WATER)) || currentState.equals(WATER)) {
                            continue;
                        }
                        chunkAccess.setBlockState(mutablePos, WATER, 0);
                        worldSurfaceHeightmap.update(localX, y, localZ, WATER);
                        oceanFloorHeightmap.update(localX, y, localZ, WATER);
                        changedBlocks++;
                    }
                }
            }
        }
        return changedBlocks;
    }

    public static void scheduleFluidUpdates(ChunkAccess chunkAccess) {
        scheduleFluidUpdates(
            chunkAccess,
            InlandWaterChunkPostProcessor::mappedWaterSurfaceAt,
            TerrainService::effectiveSolidTopYAtXZ,
            TerrainService::isInlandWaterInteriorAtXZ
        );
    }

    /** Schedules retained lake rims after every owned band has been filled/drained. */
    static int scheduleFluidUpdates(
        ChunkAccess chunkAccess,
        IntBinaryOperator waterSurfaceAt,
        IntBinaryOperator solidTopAt
    ) {
        return scheduleFluidUpdates(chunkAccess, waterSurfaceAt, solidTopAt, (x, z) -> false);
    }

    static int scheduleFluidUpdates(
        ChunkAccess chunkAccess,
        IntBinaryOperator waterSurfaceAt,
        IntBinaryOperator solidTopAt,
        BiPredicate<Integer, Integer> interiorAt
    ) {
        Objects.requireNonNull(chunkAccess, "chunkAccess");
        Objects.requireNonNull(waterSurfaceAt, "waterSurfaceAt");
        Objects.requireNonNull(solidTopAt, "solidTopAt");
        Objects.requireNonNull(interiorAt, "interiorAt");
        int minY = chunkAccess.getMinY();
        int maxY = chunkAccess.getMaxY() + 1;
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
                if (solidTopY < minY || solidTopY >= maxY || solidTopY >= surfaceY) {
                    continue;
                }
                int startY = solidTopY + 1;
                if (interiorAt.test(blockX, blockZ)) {
                    // The fill phase never schedules updates. Once every owned
                    // column is settled, include its new underwater shaft so
                    // exposed deep faces also receive normal fluid updates.
                    for (int y = solidTopY; y >= minY; y--) {
                        mutablePos.set(blockX, y, blockZ);
                        if (!hasPassableWater(chunkAccess.getBlockState(mutablePos), chunkAccess, mutablePos)) {
                            break;
                        }
                        startY = y;
                    }
                }
                for (int y = startY; y <= surfaceY; y++) {
                    mutablePos.set(blockX, y, blockZ);
                    BlockState currentState = chunkAccess.getBlockState(mutablePos);
                    if (!currentState.is(Blocks.WATER) || !currentState.getFluidState().isSource()) {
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
                                blockZ + NEIGHBOR_Z[direction]
                            );
                            BlockState neighborState = chunkAccess.getBlockState(mutablePos);
                            if (neighborState.isAir() || (!neighborState.getFluidState().isEmpty()
                                && !neighborState.getFluidState().getType().isSame(Fluids.WATER))) {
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

    private static boolean hasPassableWater(BlockState state, ChunkAccess chunkAccess, BlockPos pos) {
        return state.is(Blocks.WATER) || (!state.getFluidState().isEmpty()
            && state.getFluidState().getType().isSame(Fluids.WATER)
            && state.getCollisionShape(chunkAccess, pos).isEmpty());
    }

    private static int mappedWaterSurfaceAt(int blockX, int blockZ) {
        return TerrainService.inlandWaterKindAtXZ(blockX, blockZ) == WaterBodyKind.NONE
            ? NO_SURFACE_WATER : TerrainService.inlandWaterSurfaceYAtXZ(blockX, blockZ);
    }
}
