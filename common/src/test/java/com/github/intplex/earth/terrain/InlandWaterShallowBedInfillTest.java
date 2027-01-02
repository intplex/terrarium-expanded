package com.github.intplex.earth.terrain;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.mojang.serialization.Lifecycle;

import net.minecraft.SharedConstants;
import net.minecraft.core.BlockPos;
import net.minecraft.core.MappedRegistry;
import net.minecraft.core.RegistrationInfo;
import net.minecraft.core.Registry;
import net.minecraft.core.registries.Registries;
import net.minecraft.server.Bootstrap;
import net.minecraft.world.level.ChunkPos;
import net.minecraft.world.level.LevelHeightAccessor;
import net.minecraft.world.level.biome.Biome;
import net.minecraft.world.level.biome.BiomeGenerationSettings;
import net.minecraft.world.level.biome.BiomeSpecialEffects;
import net.minecraft.world.level.biome.Biomes;
import net.minecraft.world.level.biome.MobSpawnSettings;
import net.minecraft.world.level.block.Blocks;
import net.minecraft.world.level.block.LiquidBlock;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.level.block.state.properties.BlockStateProperties;
import net.minecraft.world.level.chunk.ProtoChunk;
import net.minecraft.world.level.chunk.UpgradeData;
import net.minecraft.world.level.levelgen.Heightmap;

import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;

import java.util.EnumSet;
import java.util.List;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.function.IntBinaryOperator;

class InlandWaterShallowBedInfillTest {
    private static final int BED_Y = 65;
    private static final int SURFACE_Y = 70;
    private static final IntBinaryOperator SINGLE_WATER_COLUMN =
            (x, z) -> x == 8 && z == 8 ? SURFACE_Y : InlandWaterChunkPostProcessor.NO_SURFACE_WATER;

    @BeforeAll
    static void bootstrapMinecraftRegistries() {
        SharedConstants.tryDetectVersion();
        Bootstrap.bootStrap();
    }

    @Test
    void disabledRepairDoesNotReadChunksOrSources() {
        assertEquals(
                0,
                InlandWaterChunkPostProcessor.infillShallowBedsAfterCarvers(
                        null,
                        false,
                        (x, z) -> {
                            throw new AssertionError("Disabled water lookup");
                        },
                        (x, z) -> {
                            throw new AssertionError("Disabled bed lookup");
                        },
                        (x, z, head) -> {
                            throw new AssertionError("Disabled raw source lookup");
                        }));
    }

    @Test
    void restoresOnlyOneMissingBedVoxelAfterOldDrainAndMarksItOnce() {
        ProtoChunk chunk = testChunk(new ChunkPos(0, 0));
        set(chunk, 8, BED_Y, 8, Blocks.CAVE_AIR.defaultBlockState());
        for (int y = BED_Y + 1; y <= SURFACE_Y; y++) {
            set(chunk, 8, y, 8, Blocks.WATER.defaultBlockState());
        }
        prime(chunk);
        assertEquals(
                5,
                InlandWaterChunkPostProcessor.fillChunk(
                        chunk, SINGLE_WATER_COLUMN, (x, z) -> BED_Y));

        assertEquals(1, repair(chunk, (x, z, head) -> head == SURFACE_Y));

        assertSource(chunk, 8, BED_Y, 8);
        for (int y = BED_Y + 1; y <= SURFACE_Y; y++) {
            assertTrue(chunk.getBlockState(new BlockPos(8, y, 8)).isAir());
        }
        assertTrue(chunk.getBlockState(new BlockPos(8, BED_Y - 1, 8)).is(Blocks.STONE));
        assertEquals(BED_Y, chunk.getHeight(Heightmap.Types.WORLD_SURFACE_WG, 8, 8));
        assertEquals(BED_Y - 1, chunk.getHeight(Heightmap.Types.OCEAN_FLOOR_WG, 8, 8));
        assertEquals(1, totalMarks(chunk));
        assertEquals(
                0,
                InlandWaterChunkPostProcessor.scheduleFluidUpdates(
                        chunk, SINGLE_WATER_COLUMN, (x, z) -> BED_Y));
        assertEquals(
                0,
                repair(
                        chunk,
                        (x, z, head) -> {
                            throw new AssertionError("Existing source needs no query");
                        }));
        assertEquals(
                1, totalMarks(chunk), "Repeat repair must not duplicate the normal fluid mark");
    }

    @Test
    void twoVoxelAndDeepOpeningsRemainCaveFirst() {
        for (int depth : List.of(2, 15, 35)) {
            ProtoChunk chunk = testChunk(new ChunkPos(0, 0));
            for (int y = BED_Y - depth + 1; y <= BED_Y; y++) {
                set(chunk, 8, y, 8, Blocks.CAVE_AIR.defaultBlockState());
            }
            prime(chunk);

            assertEquals(
                    0,
                    repair(
                            chunk,
                            (x, z, head) -> {
                                throw new AssertionError("Deep opening must not sample support");
                            }));

            for (int y = BED_Y - depth + 1; y <= SURFACE_Y; y++) {
                assertTrue(chunk.getBlockState(new BlockPos(8, y, 8)).isAir());
            }
            assertEquals(0, totalMarks(chunk));
        }
    }

    @Test
    void fluidPartialAndWaterloggedFloorsCannotSupportRepair() {
        for (BlockState floor :
                List.of(
                        Blocks.WATER.defaultBlockState(),
                        Blocks.LAVA.defaultBlockState(),
                        Blocks.STONE_SLAB.defaultBlockState(),
                        Blocks.MANGROVE_ROOTS
                                .defaultBlockState()
                                .setValue(BlockStateProperties.WATERLOGGED, true))) {
            ProtoChunk chunk = testChunk(new ChunkPos(0, 0));
            set(chunk, 8, BED_Y, 8, Blocks.AIR.defaultBlockState());
            set(chunk, 8, BED_Y - 1, 8, floor);
            prime(chunk);

            assertEquals(
                    0,
                    repair(
                            chunk,
                            (x, z, head) -> {
                                throw new AssertionError("Invalid floor needs no raw query");
                            }));

            assertTrue(chunk.getBlockState(new BlockPos(8, BED_Y, 8)).isAir());
            assertEquals(floor, chunk.getBlockState(new BlockPos(8, BED_Y - 1, 8)));
            assertEquals(0, totalMarks(chunk));
        }
    }

    @Test
    void plantsOtherFluidsPartialAndWaterloggedBedBlocksAreNeverOverwritten() {
        for (BlockState bed :
                List.of(
                        Blocks.SEAGRASS.defaultBlockState(),
                        Blocks.SHORT_GRASS.defaultBlockState(),
                        Blocks.LAVA.defaultBlockState(),
                        Blocks.STONE_SLAB.defaultBlockState(),
                        Blocks.MANGROVE_ROOTS
                                .defaultBlockState()
                                .setValue(BlockStateProperties.WATERLOGGED, true))) {
            ProtoChunk chunk = testChunk(new ChunkPos(0, 0));
            set(chunk, 8, BED_Y, 8, bed);
            prime(chunk);

            assertEquals(
                    0,
                    repair(
                            chunk,
                            (x, z, head) -> {
                                throw new AssertionError("Occupied bed needs no source query");
                            }));

            assertEquals(bed, chunk.getBlockState(new BlockPos(8, BED_Y, 8)));
            assertEquals(0, totalMarks(chunk));
        }
    }

    @Test
    void ordinaryFlowingBedWaterMayBecomeOneSupportedSource() {
        ProtoChunk chunk = testChunk(new ChunkPos(0, 0));
        set(chunk, 8, BED_Y, 8, Blocks.WATER.defaultBlockState().setValue(LiquidBlock.LEVEL, 8));
        prime(chunk);

        assertEquals(1, repair(chunk, (x, z, head) -> true));

        assertSource(chunk, 8, BED_Y, 8);
        assertTrue(
                chunk.getBlockState(new BlockPos(8, SURFACE_Y, 8)).isAir(),
                "No artificial upper source cap");
        assertEquals(1, totalMarks(chunk));
    }

    @Test
    void unsupportedOrInferredSourceColumnsRemainUntouched() {
        ProtoChunk chunk = testChunk(new ChunkPos(0, 0));
        set(chunk, 8, BED_Y, 8, Blocks.AIR.defaultBlockState());
        AtomicInteger queries = new AtomicInteger();

        assertEquals(
                0,
                repair(
                        chunk,
                        (x, z, head) -> {
                            queries.incrementAndGet();
                            return false;
                        }));

        assertEquals(1, queries.get());
        assertTrue(chunk.getBlockState(new BlockPos(8, BED_Y, 8)).isAir());
        assertEquals(0, totalMarks(chunk));
    }

    @Test
    void invalidBedAndHeadProfilesSkipRepairAndSourceQueries() {
        ProtoChunk chunk = testChunk(new ChunkPos(0, 0));
        for (int[] profile :
                List.of(
                        new int[] {0, 70},
                        new int[] {65, 65},
                        new int[] {70, 65},
                        new int[] {Integer.MIN_VALUE, 70},
                        new int[] {65, Integer.MAX_VALUE})) {
            assertEquals(
                    0,
                    InlandWaterChunkPostProcessor.infillShallowBedsAfterCarvers(
                            chunk,
                            true,
                            (x, z) -> profile[1],
                            (x, z) -> profile[0],
                            (x, z, head) -> {
                                throw new AssertionError("Invalid profile needs no source query");
                            }));
        }
        assertEquals(0, totalMarks(chunk));
    }

    @Test
    void chunkEdgeRepairReadsAndWritesOnlyItsOwnedVerticalColumn() {
        GuardedChunk chunk = testChunk(new ChunkPos(-3, 4));
        int x = chunk.getPos().getMinBlockX();
        int z = chunk.getPos().getMinBlockZ();
        set(chunk, x, BED_Y, z, Blocks.AIR.defaultBlockState());
        prime(chunk);
        chunk.guardColumn(x, z);

        assertEquals(
                1,
                InlandWaterChunkPostProcessor.infillShallowBedsAfterCarvers(
                        chunk,
                        true,
                        (px, pz) ->
                                px == x && pz == z
                                        ? SURFACE_Y
                                        : InlandWaterChunkPostProcessor.NO_SURFACE_WATER,
                        (px, pz) -> BED_Y,
                        (px, pz, head) -> px == x && pz == z && head == SURFACE_Y));

        assertSource(chunk, x, BED_Y, z);
        assertEquals(1, totalMarks(chunk));
    }

    @Test
    void sourceFailuresPropagateBeforeAnyBedWrite() {
        ProtoChunk chunk = testChunk(new ChunkPos(0, 0));
        set(chunk, 8, BED_Y, 8, Blocks.AIR.defaultBlockState());
        IllegalStateException missing =
                new IllegalStateException("Required raw water source failed");

        assertSame(
                missing,
                assertThrows(
                        IllegalStateException.class,
                        () ->
                                repair(
                                        chunk,
                                        (x, z, head) -> {
                                            throw missing;
                                        })));

        assertTrue(chunk.getBlockState(new BlockPos(8, BED_Y, 8)).isAir());
        assertEquals(0, totalMarks(chunk));
    }

    private static int repair(
            ProtoChunk chunk, InlandWaterChunkPostProcessor.RawWaterHeadSupport rawSupport) {
        return InlandWaterChunkPostProcessor.infillShallowBedsAfterCarvers(
                chunk, true, SINGLE_WATER_COLUMN, (x, z) -> BED_Y, rawSupport);
    }

    private static GuardedChunk testChunk(ChunkPos chunkPos) {
        GuardedChunk chunk = new GuardedChunk(chunkPos);
        for (int x = 0; x < 16; x++) {
            for (int z = 0; z < 16; z++) {
                for (int y = 0; y <= BED_Y; y++) {
                    set(
                            chunk,
                            chunkPos.getMinBlockX() + x,
                            y,
                            chunkPos.getMinBlockZ() + z,
                            Blocks.STONE.defaultBlockState());
                }
            }
        }
        return chunk;
    }

    private static void set(ProtoChunk chunk, int x, int y, int z, BlockState state) {
        chunk.setBlockState(new BlockPos(x, y, z), state, false);
    }

    private static void assertSource(ProtoChunk chunk, int x, int y, int z) {
        BlockState state = chunk.getBlockState(new BlockPos(x, y, z));
        assertTrue(state.is(Blocks.WATER) && state.getFluidState().isSource());
    }

    private static void prime(ProtoChunk chunk) {
        Heightmap.primeHeightmaps(
                chunk,
                EnumSet.of(Heightmap.Types.WORLD_SURFACE_WG, Heightmap.Types.OCEAN_FLOOR_WG));
    }

    private static int totalMarks(ProtoChunk chunk) {
        int count = 0;
        for (var marks : chunk.getPostProcessing()) {
            if (marks != null) {
                count += marks.size();
            }
        }
        return count;
    }

    private static Registry<Biome> testBiomeRegistry() {
        Biome plains =
                new Biome.BiomeBuilder()
                        .temperature(0.8F)
                        .downfall(0.4F)
                        .specialEffects(
                                new BiomeSpecialEffects.Builder()
                                        .fogColor(0)
                                        .waterColor(0)
                                        .waterFogColor(0)
                                        .skyColor(0)
                                        .build())
                        .mobSpawnSettings(MobSpawnSettings.EMPTY)
                        .generationSettings(BiomeGenerationSettings.EMPTY)
                        .build();
        MappedRegistry<Biome> registry = new MappedRegistry<>(Registries.BIOME, Lifecycle.stable());
        registry.register(Biomes.PLAINS, plains, RegistrationInfo.BUILT_IN);
        return registry.freeze();
    }

    private static final class GuardedChunk extends ProtoChunk {
        private boolean guarded;
        private int guardedX;
        private int guardedZ;

        GuardedChunk(ChunkPos pos) {
            super(
                    pos,
                    UpgradeData.EMPTY,
                    LevelHeightAccessor.create(0, 128),
                    testBiomeRegistry(),
                    null);
        }

        void guardColumn(int x, int z) {
            guardedX = x;
            guardedZ = z;
            guarded = true;
        }

        @Override
        public BlockState getBlockState(BlockPos pos) {
            checkOwnedColumn(pos);
            return super.getBlockState(pos);
        }

        @Override
        public BlockState setBlockState(BlockPos pos, BlockState state, boolean moved) {
            checkOwnedColumn(pos);
            return super.setBlockState(pos, state, moved);
        }

        private void checkOwnedColumn(BlockPos pos) {
            if (guarded && (pos.getX() != guardedX || pos.getZ() != guardedZ)) {
                throw new AssertionError("Unexpected lateral block access at " + pos);
            }
        }
    }
}
