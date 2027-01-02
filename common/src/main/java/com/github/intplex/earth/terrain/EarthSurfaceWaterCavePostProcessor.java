package com.github.intplex.earth.terrain;

import it.unimi.dsi.fastutil.ints.IntArrayFIFOQueue;

import net.minecraft.core.BlockPos;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.level.chunk.ChunkAccess;
import net.minecraft.world.level.levelgen.Heightmap;
import net.minecraft.world.level.material.Fluid;
import net.minecraft.world.level.material.Fluids;

import java.util.Arrays;
import java.util.BitSet;
import java.util.Objects;
import java.util.function.IntBinaryOperator;

public final class EarthSurfaceWaterCavePostProcessor {
    static final int NO_SURFACE_WATER = MappedWaterPolicy.NO_SURFACE_WATER;
    private static final int CHUNK_WIDTH = 16;
    private static final int CHUNK_AREA = CHUNK_WIDTH * CHUNK_WIDTH;
    private static final int[] NEIGHBOR_X = {0, 0, -1, 1, 0, 0};
    private static final int[] NEIGHBOR_Y = {-1, 1, 0, 0, 0, 0};
    private static final int[] NEIGHBOR_Z = {0, 0, 0, 0, -1, 1};

    private EarthSurfaceWaterCavePostProcessor() {}

    /**
     * Floods air carved into a surface ocean. Inland water gives priority to actual cave openings
     * and is handled separately without source flooding. Ocean propagation follows actual
     * connectivity and is capped by each column's mapped ocean or terrain surface. Dry terrain
     * roofs restrict eligible cells without lowering the source head. Existing exposed fluid fronts
     * are scheduled for normal fluid propagation.
     */
    public static int floodOceanConnectedCaves(
            ChunkAccess chunkAccess, int seaLevel, BlockState surfaceFluid) {
        return floodSurfaceConnectedCaves(
                chunkAccess,
                surfaceFluid,
                (blockX, blockZ) ->
                        oceanSurfaceYAt(
                                TerrainService.effectiveSolidTopYAtXZ(blockX, blockZ),
                                seaLevel,
                                TerrainService.isOceanAtXZ(blockX, blockZ)),
                TerrainService::effectiveSolidTopYAtXZ);
    }

    static int floodSurfaceConnectedCaves(
            ChunkAccess chunkAccess,
            BlockState surfaceFluid,
            IntBinaryOperator surfaceWaterYAt,
            IntBinaryOperator solidTopYAt) {
        Objects.requireNonNull(chunkAccess, "chunkAccess");
        Objects.requireNonNull(surfaceFluid, "surfaceFluid");
        Objects.requireNonNull(surfaceWaterYAt, "surfaceWaterYAt");
        Objects.requireNonNull(solidTopYAt, "solidTopYAt");

        if (surfaceFluid.getFluidState().isEmpty()) {
            return 0;
        }

        int minY = chunkAccess.getMinBuildHeight();
        int maxY = chunkAccess.getMaxBuildHeight();
        int chunkMinX = chunkAccess.getPos().getMinBlockX();
        int chunkMinZ = chunkAccess.getPos().getMinBlockZ();
        int[] columnWaterSurfaces = new int[CHUNK_AREA];
        int[] columnFillCeilings = new int[CHUNK_AREA];
        Arrays.fill(columnWaterSurfaces, NO_SURFACE_WATER);
        int highestWaterSurface = NO_SURFACE_WATER;

        for (int localZ = 0; localZ < CHUNK_WIDTH; localZ++) {
            int blockZ = chunkMinZ + localZ;
            for (int localX = 0; localX < CHUNK_WIDTH; localX++) {
                int blockX = chunkMinX + localX;
                int columnIndex = columnIndex(localX, localZ);
                int surfaceY = surfaceWaterYAt.applyAsInt(blockX, blockZ);
                if (surfaceY < minY || surfaceY >= maxY) {
                    // A connected cave may extend beneath a dry neighboring
                    // column, but the repair must never turn that column's
                    // exposed air into a lake extension.
                    columnFillCeilings[columnIndex] = solidTopYAt.applyAsInt(blockX, blockZ);
                    continue;
                }
                columnWaterSurfaces[columnIndex] = surfaceY;
                // Inland-water heights can legitimately differ between
                // adjacent columns. Treat the mapped height as a hard local
                // ceiling rather than spreading the highest water head across
                // the entire connected surface.
                columnFillCeilings[columnIndex] = surfaceY;
                highestWaterSurface = Math.max(highestWaterSurface, surfaceY);
            }
        }

        if (highestWaterSurface == NO_SURFACE_WATER) {
            return 0;
        }

        int floodHeight = highestWaterSurface - minY + 1;
        int[] waterHeads = new int[floodHeight * CHUNK_AREA];
        Arrays.fill(waterHeads, NO_SURFACE_WATER);
        BitSet scheduledUpdates = new BitSet(waterHeads.length);
        Fluid surfaceFluidType = surfaceFluid.getFluidState().getType();
        BoundaryProfiles boundaryProfiles =
                new BoundaryProfiles(
                        chunkMinX,
                        chunkMinZ,
                        minY,
                        maxY,
                        surfaceWaterYAt,
                        solidTopYAt,
                        surfaceFluidType.isSame(Fluids.WATER));
        IntArrayFIFOQueue queue = new IntArrayFIFOQueue();
        BlockPos.MutableBlockPos mutablePos = new BlockPos.MutableBlockPos();

        for (int localZ = 0; localZ < CHUNK_WIDTH; localZ++) {
            for (int localX = 0; localX < CHUNK_WIDTH; localX++) {
                int surfaceY = columnWaterSurfaces[columnIndex(localX, localZ)];
                if (surfaceY == NO_SURFACE_WATER) {
                    continue;
                }
                int index = blockIndex(localX, surfaceY - minY, localZ);
                mutablePos.set(chunkMinX + localX, surfaceY, chunkMinZ + localZ);
                BlockState seedState = chunkAccess.getBlockState(mutablePos);
                if (hasPassableFluid(seedState, surfaceFluidType, chunkAccess, mutablePos)) {
                    waterHeads[index] = surfaceY;
                    queue.enqueue(index);
                }
            }
        }

        Heightmap worldSurfaceHeightmap =
                chunkAccess.getOrCreateHeightmapUnprimed(Heightmap.Types.WORLD_SURFACE_WG);
        Heightmap oceanFloorHeightmap =
                chunkAccess.getOrCreateHeightmapUnprimed(Heightmap.Types.OCEAN_FLOOR_WG);
        int filledBlocks = 0;

        while (queue.size() > 0) {
            int index = queue.dequeueInt();
            int waterHead = waterHeads[index];
            int relativeY = index / CHUNK_AREA;
            int columnIndex = index % CHUNK_AREA;
            int localZ = columnIndex / CHUNK_WIDTH;
            int localX = columnIndex % CHUNK_WIDTH;
            int blockY = minY + relativeY;
            mutablePos.set(chunkMinX + localX, blockY, chunkMinZ + localZ);
            BlockState currentState = chunkAccess.getBlockState(mutablePos);
            boolean convertedToSource = false;

            if (currentState.isAir() || isNonSourceSurfaceFluid(currentState, surfaceFluid)) {
                chunkAccess.setBlockState(mutablePos, surfaceFluid, false);
                worldSurfaceHeightmap.update(localX, blockY, localZ, surfaceFluid);
                oceanFloorHeightmap.update(localX, blockY, localZ, surfaceFluid);
                convertedToSource = true;
                filledBlocks++;
            }
            boolean needsFluidUpdate =
                    convertedToSource
                            && (localX == 0 || localX == 15 || localZ == 0 || localZ == 15);

            for (int direction = 0; direction < NEIGHBOR_X.length; direction++) {
                int neighborX = localX + NEIGHBOR_X[direction];
                int neighborRelativeY = relativeY + NEIGHBOR_Y[direction];
                int neighborZ = localZ + NEIGHBOR_Z[direction];
                if (neighborRelativeY < 0 || neighborRelativeY >= floodHeight) {
                    continue;
                }
                if (neighborX < 0
                        || neighborX >= CHUNK_WIDTH
                        || neighborZ < 0
                        || neighborZ >= CHUNK_WIDTH) {
                    // Only mapped source profiles are read outside the owned
                    // chunk. CARVERS does not guarantee carved neighbor data.
                    boolean boundaryNeedsUpdate =
                            boundaryProfiles.needsFluidUpdate(neighborX, blockY, neighborZ);
                    needsFluidUpdate |= boundaryNeedsUpdate;
                    continue;
                }
                int neighborColumnIndex = columnIndex(neighborX, neighborZ);
                int neighborCeiling = columnFillCeilings[neighborColumnIndex];
                int neighborWaterHead =
                        columnWaterSurfaces[neighborColumnIndex] == NO_SURFACE_WATER
                                ? waterHead
                                : Math.min(waterHead, neighborCeiling);
                int neighborY = minY + neighborRelativeY;
                if (neighborY > neighborCeiling || neighborY > neighborWaterHead) {
                    // The source pass must respect the mapped ceiling. A
                    // horizontal or downward exposed face still needs a fluid
                    // tick, so vanilla can produce flowing/falling water there.
                    // Upward air is the ordinary top of every flat water body.
                    if (NEIGHBOR_Y[direction] <= 0) {
                        mutablePos.set(chunkMinX + neighborX, neighborY, chunkMinZ + neighborZ);
                        if (chunkAccess.getBlockState(mutablePos).isAir()) {
                            needsFluidUpdate = true;
                        }
                    }
                    continue;
                }
                tryReach(
                        chunkAccess,
                        surfaceFluidType,
                        chunkMinX,
                        chunkMinZ,
                        minY,
                        blockIndex(neighborX, neighborRelativeY, neighborZ),
                        neighborWaterHead,
                        waterHeads,
                        queue,
                        mutablePos);
            }
            if (needsFluidUpdate && !scheduledUpdates.get(index)) {
                mutablePos.set(chunkMinX + localX, blockY, chunkMinZ + localZ);
                chunkAccess.markPosForPostprocessing(mutablePos);
                scheduledUpdates.set(index);
            }
        }

        return filledBlocks;
    }

    static int oceanSurfaceYAt(int solidTopY, int seaLevel, boolean ocean) {
        return MappedWaterPolicy.mappedWaterSurfaceY(solidTopY, seaLevel, ocean, false, 0);
    }

    private static void tryReach(
            ChunkAccess chunkAccess,
            Fluid surfaceFluidType,
            int chunkMinX,
            int chunkMinZ,
            int minY,
            int index,
            int waterHead,
            int[] waterHeads,
            IntArrayFIFOQueue queue,
            BlockPos.MutableBlockPos mutablePos) {
        if (waterHead <= waterHeads[index]) {
            return;
        }
        int relativeY = index / CHUNK_AREA;
        int columnIndex = index % CHUNK_AREA;
        int localZ = columnIndex / CHUNK_WIDTH;
        int localX = columnIndex % CHUNK_WIDTH;
        int blockY = minY + relativeY;
        if (blockY > waterHead) {
            return;
        }

        mutablePos.set(chunkMinX + localX, blockY, chunkMinZ + localZ);
        BlockState state = chunkAccess.getBlockState(mutablePos);
        if (!state.isAir() && !hasPassableFluid(state, surfaceFluidType, chunkAccess, mutablePos)) {
            return;
        }

        waterHeads[index] = waterHead;
        queue.enqueue(index);
    }

    private static boolean hasPassableFluid(
            BlockState state, Fluid surfaceFluidType, ChunkAccess chunkAccess, BlockPos pos) {
        return !state.getFluidState().isEmpty()
                && state.getFluidState().getType().isSame(surfaceFluidType)
                && state.getCollisionShape(chunkAccess, pos).isEmpty();
    }

    private static boolean isNonSourceSurfaceFluid(BlockState state, BlockState surfaceFluid) {
        return state.getBlock() == surfaceFluid.getBlock() && !state.equals(surfaceFluid);
    }

    /** Caches the four outside faces without touching neighboring chunk states. */
    private static final class BoundaryProfiles {
        private final int chunkMinX;
        private final int chunkMinZ;
        private final int minY;
        private final int maxY;
        private final IntBinaryOperator surfaceWaterYAt;
        private final IntBinaryOperator solidTopYAt;
        private final boolean mappedBandMatchesFluid;
        private final boolean[] sampled = new boolean[CHUNK_WIDTH * 4];
        private final int[] waterSurfaces = new int[CHUNK_WIDTH * 4];
        private final int[] solidTops = new int[CHUNK_WIDTH * 4];

        private BoundaryProfiles(
                int chunkMinX,
                int chunkMinZ,
                int minY,
                int maxY,
                IntBinaryOperator surfaceWaterYAt,
                IntBinaryOperator solidTopYAt,
                boolean mappedBandMatchesFluid) {
            this.chunkMinX = chunkMinX;
            this.chunkMinZ = chunkMinZ;
            this.minY = minY;
            this.maxY = maxY;
            this.surfaceWaterYAt = surfaceWaterYAt;
            this.solidTopYAt = solidTopYAt;
            this.mappedBandMatchesFluid = mappedBandMatchesFluid;
        }

        private boolean needsFluidUpdate(int neighborX, int blockY, int neighborZ) {
            // The generic mapped-profile API only guarantees the usual water
            // family. Other default fluids retain conservative boundary ticks.
            if (!mappedBandMatchesFluid) {
                return true;
            }
            int profileIndex;
            if (neighborX < 0) {
                profileIndex = neighborZ;
            } else if (neighborX >= CHUNK_WIDTH) {
                profileIndex = CHUNK_WIDTH + neighborZ;
            } else if (neighborZ < 0) {
                profileIndex = CHUNK_WIDTH * 2 + neighborX;
            } else {
                profileIndex = CHUNK_WIDTH * 3 + neighborX;
            }
            if (!sampled[profileIndex]) {
                int blockX = chunkMinX + neighborX;
                int blockZ = chunkMinZ + neighborZ;
                waterSurfaces[profileIndex] = surfaceWaterYAt.applyAsInt(blockX, blockZ);
                solidTops[profileIndex] = solidTopYAt.applyAsInt(blockX, blockZ);
                sampled[profileIndex] = true;
            }

            int waterSurface = waterSurfaces[profileIndex];
            int solidTop = solidTops[profileIndex];
            if (waterSurface < minY
                    || waterSurface >= maxY
                    || solidTop < minY
                    || solidTop >= maxY) {
                return true;
            }
            // The envelope pass guarantees ocean fluid only in this band.
            // At or below the mapped floor a carved opening is still possible;
            // above the head a waterfall is possible. Both need normal ticks.
            return blockY <= solidTop || blockY > waterSurface;
        }
    }

    private static int columnIndex(int localX, int localZ) {
        return localZ * CHUNK_WIDTH + localX;
    }

    private static int blockIndex(int localX, int relativeY, int localZ) {
        return relativeY * CHUNK_AREA + columnIndex(localX, localZ);
    }
}
