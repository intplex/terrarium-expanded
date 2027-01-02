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
import net.minecraft.world.level.chunk.status.ChunkStatus;
import net.minecraft.world.level.levelgen.Heightmap;
import net.minecraft.world.level.lighting.LevelLightEngine;

import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;

import java.util.EnumSet;
import java.util.List;
import java.util.function.IntBinaryOperator;

class InlandWaterChunkPostProcessorTest {
    private static final int BED_Y = 65;
    private static final int SURFACE_Y = 70;
    private static final IntBinaryOperator SINGLE_LAKE =
            (x, z) -> x == 8 && z == 8 ? SURFACE_Y : InlandWaterChunkPostProcessor.NO_SURFACE_WATER;

    @BeforeAll
    static void bootstrapMinecraftRegistries() {
        SharedConstants.tryDetectVersion();
        Bootstrap.bootStrap();
    }

    @Test
    void intactBedPreservesLakeAboveASealedDryCave() {
        ProtoChunk chunk = testChunk(new ChunkPos(0, 0));
        set(chunk, 8, 64, 8, Blocks.CAVE_AIR.defaultBlockState());
        prime(chunk);

        assertEquals(
                5, InlandWaterChunkPostProcessor.fillChunk(chunk, SINGLE_LAKE, (x, z) -> BED_Y));

        for (int y = 66; y <= SURFACE_Y; y++) {
            assertSource(chunk, 8, y, 8);
        }
        assertTrue(chunk.getBlockState(new BlockPos(8, 64, 8)).isAir());
        assertTrue(chunk.getBlockState(new BlockPos(8, BED_Y, 8)).is(Blocks.STONE));
        assertEquals(SURFACE_Y, chunk.getHeight(Heightmap.Types.WORLD_SURFACE_WG, 8, 8));
        assertEquals(BED_Y, chunk.getHeight(Heightmap.Types.OCEAN_FLOOR_WG, 8, 8));
    }

    @Test
    void completeLakeCaveInfillWaitsUntilNearbyFeaturesAreFinished() {
        ProtoChunk chunk = testChunk(new ChunkPos(0, 0));
        openBed(chunk, 8, 8, Blocks.CAVE_AIR.defaultBlockState());
        prime(chunk);

        for (ChunkStatus stage : List.of(ChunkStatus.NOISE, ChunkStatus.CARVERS)) {
            chunk.setPersistedStatus(stage);
            assertEquals(
                    0,
                    InlandWaterChunkPostProcessor.fillChunkBeforeFeatures(
                            chunk,
                            SINGLE_LAKE,
                            (x, z) -> BED_Y,
                            (x, z) -> true,
                            (x, z) -> WaterBodyKind.LAKE));
            for (int y = 31; y <= SURFACE_Y; y++) {
                assertTrue(
                        chunk.getBlockState(new BlockPos(8, y, 8)).isAir(),
                        "Complete-lake infill must preserve the pre-feature water context");
            }
        }
        prepareLighting(chunk);
        assertEquals(
                40,
                InlandWaterChunkPostProcessor.infillCompleteLakeCavesBeforeLighting(
                        chunk,
                        true,
                        SINGLE_LAKE,
                        (x, z) -> BED_Y,
                        (x, z) -> true,
                        (x, z) -> WaterBodyKind.LAKE));
        for (int y = 31; y <= SURFACE_Y; y++) {
            assertSource(chunk, 8, y, 8);
        }
        assertTrue(chunk.getBlockState(new BlockPos(8, 30, 8)).is(Blocks.STONE));
        assertEquals(
                5,
                totalMarks(chunk),
                "Only the five upper band cells have exposed faces in this enclosed shaft");
        assertEquals(SURFACE_Y, chunk.getHeight(Heightmap.Types.WORLD_SURFACE_WG, 8, 8));
        assertEquals(30, chunk.getHeight(Heightmap.Types.OCEAN_FLOOR_WG, 8, 8));
    }

    @Test
    void unresolvedWaterInteriorRetainsItsExistingNoiseStageSubmersion() {
        ProtoChunk chunk = testChunk(new ChunkPos(0, 0));
        openBed(chunk, 8, 8, Blocks.CAVE_AIR.defaultBlockState());
        prime(chunk);

        assertEquals(
                40,
                InlandWaterChunkPostProcessor.fillChunkBeforeFeatures(
                        chunk,
                        SINGLE_LAKE,
                        (x, z) -> BED_Y,
                        (x, z) -> true,
                        (x, z) -> WaterBodyKind.RIVER));
        for (int y = 31; y <= SURFACE_Y; y++) {
            assertSource(chunk, 8, y, 8);
        }
    }

    @Test
    void completeLakeStillGetsOrdinaryNoiseStageWaterAboveAnIntactBed() {
        ProtoChunk chunk = testChunk(new ChunkPos(0, 0));
        set(chunk, 8, 64, 8, Blocks.CAVE_AIR.defaultBlockState());
        prime(chunk);

        assertEquals(
                5,
                InlandWaterChunkPostProcessor.fillChunkBeforeFeatures(
                        chunk,
                        SINGLE_LAKE,
                        (x, z) -> BED_Y,
                        (x, z) -> true,
                        (x, z) -> WaterBodyKind.LAKE));
        for (int y = 66; y <= SURFACE_Y; y++) {
            assertSource(chunk, 8, y, 8);
        }
        assertTrue(chunk.getBlockState(new BlockPos(8, 64, 8)).isAir());
        assertTrue(chunk.getBlockState(new BlockPos(8, BED_Y, 8)).is(Blocks.STONE));
    }

    @Test
    void lateInfillSkipsDisabledEarlierAndCompletedChunksBeforeSamplingSources() {
        ProtoChunk chunk = testChunk(new ChunkPos(0, 0));
        openBed(chunk, 8, 8, Blocks.CAVE_AIR.defaultBlockState());
        IntBinaryOperator unexpectedSample =
                (x, z) -> {
                    throw new AssertionError(
                            "Inactive late pass must not sample terrain or water sources");
                };
        for (ChunkStatus stage :
                List.of(
                        ChunkStatus.EMPTY,
                        ChunkStatus.NOISE,
                        ChunkStatus.CARVERS,
                        ChunkStatus.FEATURES,
                        ChunkStatus.LIGHT,
                        ChunkStatus.FULL)) {
            chunk.setPersistedStatus(stage);
            assertEquals(
                    0,
                    InlandWaterChunkPostProcessor.infillCompleteLakeCavesBeforeLighting(
                            chunk,
                            true,
                            unexpectedSample,
                            unexpectedSample,
                            (x, z) -> {
                                throw new AssertionError("Unexpected interior source sampling");
                            },
                            (x, z) -> {
                                throw new AssertionError("Unexpected water-kind source sampling");
                            }));
            // The public entry point must also reject completed/earlier chunks
            // before requiring an Earth runtime context.
            InlandWaterChunkPostProcessor.infillCompleteLakeCavesBeforeLighting(chunk);
        }
        prepareLighting(chunk);
        assertEquals(
                0,
                InlandWaterChunkPostProcessor.infillCompleteLakeCavesBeforeLighting(
                        chunk,
                        false,
                        unexpectedSample,
                        unexpectedSample,
                        (x, z) -> {
                            throw new AssertionError("Unexpected disabled interior sampling");
                        },
                        (x, z) -> {
                            throw new AssertionError("Unexpected disabled water-kind sampling");
                        }));
        assertTrue(chunk.getBlockState(new BlockPos(8, SURFACE_Y, 8)).isAir());
        assertEquals(0, totalMarks(chunk));
    }

    @Test
    void lateInfillSelectsOnlyCertifiedCompleteLakeColumns() {
        ProtoChunk chunk = testChunk(new ChunkPos(0, 0));
        for (int x = 8; x <= 11; x++) {
            openBed(chunk, x, 8, Blocks.CAVE_AIR.defaultBlockState());
        }
        prime(chunk);
        prepareLighting(chunk);
        IntBinaryOperator completeLakeHead =
                (x, z) -> {
                    assertEquals(
                            8,
                            x,
                            "Other water kinds and uncertified lake shores must not reach head sampling");
                    assertEquals(8, z);
                    return SURFACE_Y;
                };

        assertEquals(
                40,
                InlandWaterChunkPostProcessor.infillCompleteLakeCavesBeforeLighting(
                        chunk,
                        true,
                        completeLakeHead,
                        (x, z) -> BED_Y,
                        (x, z) -> z == 8 && x >= 8 && x <= 10,
                        (x, z) ->
                                switch (x) {
                                    case 8, 11 -> WaterBodyKind.LAKE;
                                    case 9 -> WaterBodyKind.RIVER;
                                    default -> WaterBodyKind.NONE;
                                }));

        for (int y = 31; y <= SURFACE_Y; y++) {
            assertSource(chunk, 8, y, 8);
            for (int x = 9; x <= 11; x++) {
                assertTrue(chunk.getBlockState(new BlockPos(x, y, 8)).isAir());
            }
        }
        assertEquals(40, totalMarks(chunk));
        assertTrue(chunk.getBlockState(new BlockPos(8, 30, 8)).is(Blocks.STONE));
    }

    @Test
    void bothNoiseAirAndCarverCaveAirBreachesKeepTheirMappedWaterBandOpen() {
        for (BlockState air :
                List.of(Blocks.AIR.defaultBlockState(), Blocks.CAVE_AIR.defaultBlockState())) {
            ProtoChunk chunk = testChunk(new ChunkPos(0, 0));
            openBed(chunk, 8, 8, air);
            prime(chunk);

            assertEquals(
                    0,
                    InlandWaterChunkPostProcessor.fillChunk(chunk, SINGLE_LAKE, (x, z) -> BED_Y));

            for (int y = 31; y <= SURFACE_Y; y++) {
                assertTrue(
                        chunk.getBlockState(new BlockPos(8, y, 8)).isAir(),
                        "Unexpected water at Y=" + y);
            }
        }
    }

    @Test
    void carverBreakingAnEarlierNoiseStageBedDrainsTheAlreadyFilledBand() {
        ProtoChunk chunk = testChunk(new ChunkPos(0, 0));
        prime(chunk);
        InlandWaterChunkPostProcessor.fillChunk(chunk, SINGLE_LAKE, (x, z) -> BED_Y);
        assertSource(chunk, 8, SURFACE_Y, 8);
        openBed(chunk, 8, 8, Blocks.CAVE_AIR.defaultBlockState());
        prime(chunk);

        assertEquals(
                5, InlandWaterChunkPostProcessor.fillChunk(chunk, SINGLE_LAKE, (x, z) -> BED_Y));

        for (int y = 31; y <= SURFACE_Y; y++) {
            assertTrue(chunk.getBlockState(new BlockPos(8, y, 8)).isAir());
        }
        assertEquals(30, chunk.getHeight(Heightmap.Types.WORLD_SURFACE_WG, 8, 8));
        assertEquals(30, chunk.getHeight(Heightmap.Types.OCEAN_FLOOR_WG, 8, 8));
    }

    @Test
    void fluidIsNotABedButAFullCollisionWaterloggedBlockClosesTheBed() {
        ProtoChunk chunk = testChunk(new ChunkPos(0, 0));
        set(chunk, 8, BED_Y, 8, Blocks.WATER.defaultBlockState());
        prime(chunk);
        assertEquals(
                0, InlandWaterChunkPostProcessor.fillChunk(chunk, SINGLE_LAKE, (x, z) -> BED_Y));
        assertTrue(chunk.getBlockState(new BlockPos(8, SURFACE_Y, 8)).isAir());
        assertSource(chunk, 8, BED_Y, 8);

        set(
                chunk,
                8,
                BED_Y,
                8,
                Blocks.MANGROVE_ROOTS
                        .defaultBlockState()
                        .setValue(BlockStateProperties.WATERLOGGED, true));
        assertEquals(
                5, InlandWaterChunkPostProcessor.fillChunk(chunk, SINGLE_LAKE, (x, z) -> BED_Y));
        assertSource(chunk, 8, SURFACE_Y, 8);
        assertTrue(chunk.getBlockState(new BlockPos(8, BED_Y, 8)).is(Blocks.MANGROVE_ROOTS));
    }

    @Test
    void drainageOnlyRemovesOrdinaryWaterInsideItsArtificialBand() {
        ProtoChunk chunk = testChunk(new ChunkPos(0, 0));
        openBed(chunk, 8, 8, Blocks.AIR.defaultBlockState());
        set(chunk, 8, 40, 8, Blocks.WATER.defaultBlockState());
        set(chunk, 8, 66, 8, Blocks.WATER.defaultBlockState());
        set(chunk, 8, 67, 8, Blocks.WATER.defaultBlockState().setValue(LiquidBlock.LEVEL, 8));
        set(chunk, 8, 68, 8, Blocks.LAVA.defaultBlockState());
        set(chunk, 8, 69, 8, Blocks.STONE.defaultBlockState());
        set(
                chunk,
                8,
                70,
                8,
                Blocks.MANGROVE_ROOTS
                        .defaultBlockState()
                        .setValue(BlockStateProperties.WATERLOGGED, true));
        set(chunk, 8, 71, 8, Blocks.WATER.defaultBlockState());
        prime(chunk);

        assertEquals(
                2, InlandWaterChunkPostProcessor.fillChunk(chunk, SINGLE_LAKE, (x, z) -> BED_Y));

        assertTrue(chunk.getBlockState(new BlockPos(8, 66, 8)).isAir());
        assertTrue(chunk.getBlockState(new BlockPos(8, 67, 8)).isAir());
        assertTrue(chunk.getBlockState(new BlockPos(8, 68, 8)).is(Blocks.LAVA));
        assertTrue(chunk.getBlockState(new BlockPos(8, 69, 8)).is(Blocks.STONE));
        assertTrue(chunk.getBlockState(new BlockPos(8, 70, 8)).is(Blocks.MANGROVE_ROOTS));
        assertSource(chunk, 8, 40, 8);
        assertSource(chunk, 8, 71, 8);
    }

    @Test
    void retainedLakeRimGetsFluidTicksEvenWhenThereAreNoOceanSeeds() {
        ProtoChunk chunk = testChunk(new ChunkPos(0, 0));
        openBed(chunk, 8, 8, Blocks.CAVE_AIR.defaultBlockState());
        IntBinaryOperator lake =
                (x, z) ->
                        z == 8 && x >= 7 && x <= 9
                                ? SURFACE_Y
                                : InlandWaterChunkPostProcessor.NO_SURFACE_WATER;
        prime(chunk);
        InlandWaterChunkPostProcessor.fillChunk(chunk, lake, (x, z) -> BED_Y);

        assertEquals(
                0,
                EarthSurfaceWaterCavePostProcessor.floodSurfaceConnectedCaves(
                        chunk,
                        Blocks.WATER.defaultBlockState(),
                        (x, z) ->
                                EarthSurfaceWaterCavePostProcessor.oceanSurfaceYAt(
                                        BED_Y, 63, false),
                        (x, z) -> BED_Y));
        assertEquals(
                10,
                InlandWaterChunkPostProcessor.scheduleFluidUpdates(chunk, lake, (x, z) -> BED_Y));

        assertSource(chunk, 7, SURFACE_Y, 8);
        assertSource(chunk, 9, SURFACE_Y, 8);
        assertEquals(1, marksAt(chunk, new BlockPos(7, SURFACE_Y, 8)));
        assertEquals(1, marksAt(chunk, new BlockPos(9, SURFACE_Y, 8)));
        for (int y = 31; y <= SURFACE_Y; y++) {
            assertTrue(chunk.getBlockState(new BlockPos(8, y, 8)).isAir());
        }
    }

    @Test
    void flatLakeOnlySchedulesConservativeOwnedEdgesAndDeduplicatesCorners() {
        ProtoChunk chunk = testChunk(new ChunkPos(-3, 4));
        IntBinaryOperator lake = (x, z) -> SURFACE_Y;
        prime(chunk);
        InlandWaterChunkPostProcessor.fillChunk(chunk, lake, (x, z) -> BED_Y);

        assertEquals(
                60 * 5,
                InlandWaterChunkPostProcessor.scheduleFluidUpdates(chunk, lake, (x, z) -> BED_Y));

        assertEquals(
                0,
                marksAt(chunk, new BlockPos(-40, SURFACE_Y, 72)),
                "UP-only lake surface needs no tick");
        assertEquals(
                1, marksAt(chunk, new BlockPos(-48, SURFACE_Y, 64)), "A corner is marked once");
        assertEquals(1, marksAt(chunk, new BlockPos(-33, 66, 79)));
        assertEquals(60 * 5, totalMarks(chunk));
    }

    @Test
    void invalidNumericProfilesDoNotModifyUnrelatedColumnsOrOverflow() {
        ProtoChunk chunk = testChunk(new ChunkPos(0, 0));
        prime(chunk);
        assertEquals(
                0,
                InlandWaterChunkPostProcessor.fillChunk(
                        chunk, SINGLE_LAKE, (x, z) -> Integer.MAX_VALUE));
        assertEquals(
                0,
                InlandWaterChunkPostProcessor.scheduleFluidUpdates(
                        chunk, SINGLE_LAKE, (x, z) -> Integer.MIN_VALUE));
        assertEquals(
                0,
                InlandWaterChunkPostProcessor.fillChunk(
                        chunk, (x, z) -> Integer.MAX_VALUE, (x, z) -> BED_Y));
        assertTrue(chunk.getBlockState(new BlockPos(8, SURFACE_Y, 8)).isAir());
        assertEquals(0, totalMarks(chunk));
    }

    @Test
    void requiredSourceSamplingFailuresArePropagated() {
        ProtoChunk chunk = testChunk(new ChunkPos(0, 0));
        IllegalStateException missing =
                new IllegalStateException("Required surface water source unavailable");
        assertSame(
                missing,
                assertThrows(
                        IllegalStateException.class,
                        () ->
                                InlandWaterChunkPostProcessor.fillChunk(
                                        chunk,
                                        SINGLE_LAKE,
                                        (x, z) -> {
                                            throw missing;
                                        })));
        assertSame(
                missing,
                assertThrows(
                        IllegalStateException.class,
                        () ->
                                InlandWaterChunkPostProcessor.scheduleFluidUpdates(
                                        chunk,
                                        SINGLE_LAKE,
                                        (x, z) -> {
                                            throw missing;
                                        })));
    }

    @Test
    void loweredInlandBedDoesNotBecomeAnOceanFloodSeed() {
        assertEquals(
                EarthSurfaceWaterCavePostProcessor.NO_SURFACE_WATER,
                EarthSurfaceWaterCavePostProcessor.oceanSurfaceYAt(58, 63, false));
        assertEquals(62, EarthSurfaceWaterCavePostProcessor.oceanSurfaceYAt(58, 63, true));
        assertEquals(
                EarthSurfaceWaterCavePostProcessor.NO_SURFACE_WATER,
                EarthSurfaceWaterCavePostProcessor.oceanSurfaceYAt(62, 63, true));
    }

    @Test
    void certifiedSubmergedInteriorsKeepTheirHeadAndFillOnlyAnActualVerticalOpening() {
        for (BlockState air :
                List.of(Blocks.AIR.defaultBlockState(), Blocks.CAVE_AIR.defaultBlockState())) {
            ProtoChunk chunk = testChunk(new ChunkPos(0, 0));
            openBed(chunk, 8, 8, air);
            prime(chunk);

            assertEquals(
                    40,
                    InlandWaterChunkPostProcessor.fillChunk(
                            chunk, SINGLE_LAKE, (x, z) -> BED_Y, (x, z) -> true));

            for (int y = 31; y <= SURFACE_Y; y++) {
                assertSource(chunk, 8, y, 8);
            }
            assertTrue(chunk.getBlockState(new BlockPos(8, 30, 8)).is(Blocks.STONE));
            assertEquals(SURFACE_Y, chunk.getHeight(Heightmap.Types.WORLD_SURFACE_WG, 8, 8));
            assertEquals(30, chunk.getHeight(Heightmap.Types.OCEAN_FLOOR_WG, 8, 8));
            assertEquals(
                    0,
                    totalMarks(chunk),
                    "NOISE fill must not enqueue duplicate final-stage updates");
        }
    }

    @Test
    void certifiedInteriorWithAnIntactBedPreservesItsSealedLowerCave() {
        ProtoChunk chunk = testChunk(new ChunkPos(0, 0));
        set(chunk, 8, 64, 8, Blocks.CAVE_AIR.defaultBlockState());
        prime(chunk);

        assertEquals(
                5,
                InlandWaterChunkPostProcessor.fillChunk(
                        chunk, SINGLE_LAKE, (x, z) -> BED_Y, (x, z) -> true));

        assertSource(chunk, 8, SURFACE_Y, 8);
        assertTrue(chunk.getBlockState(new BlockPos(8, BED_Y, 8)).is(Blocks.STONE));
        assertTrue(chunk.getBlockState(new BlockPos(8, 64, 8)).isAir());
        assertEquals(
                5,
                InlandWaterChunkPostProcessor.scheduleFluidUpdates(
                        chunk, SINGLE_LAKE, (x, z) -> BED_Y, (x, z) -> true),
                "Only the five exposed ordinary band cells need updates");
        assertEquals(0, marksAt(chunk, new BlockPos(8, 64, 8)));
    }

    @Test
    void laterCarverBreachesStaySubmergedOnlyForCertifiedInteriorColumns() {
        ProtoChunk chunk = testChunk(new ChunkPos(0, 0));
        prime(chunk);
        InlandWaterChunkPostProcessor.fillChunk(
                chunk, SINGLE_LAKE, (x, z) -> BED_Y, (x, z) -> true);
        openBed(chunk, 8, 8, Blocks.CAVE_AIR.defaultBlockState());
        prime(chunk);

        assertEquals(
                35,
                InlandWaterChunkPostProcessor.fillChunk(
                        chunk, SINGLE_LAKE, (x, z) -> BED_Y, (x, z) -> true));

        for (int y = 31; y <= SURFACE_Y; y++) {
            assertSource(chunk, 8, y, 8);
        }
        assertEquals(
                0,
                InlandWaterChunkPostProcessor.fillChunk(
                        chunk, SINGLE_LAKE, (x, z) -> BED_Y, (x, z) -> true),
                "Repeat generation pass is idempotent");
        assertEquals(0, totalMarks(chunk));
    }

    @Test
    void protectedShaftDoesNotSourceFillAnAdjacentExposedShoreOrDryCave() {
        ProtoChunk chunk = testChunk(new ChunkPos(0, 0));
        for (int x = 8; x <= 10; x++) {
            openBed(chunk, x, 8, Blocks.AIR.defaultBlockState());
        }
        for (int y = 66; y <= SURFACE_Y; y++) {
            set(chunk, 9, y, 8, Blocks.WATER.defaultBlockState());
        }
        IntBinaryOperator lake =
                (x, z) ->
                        z == 8 && (x == 8 || x == 9)
                                ? SURFACE_Y
                                : InlandWaterChunkPostProcessor.NO_SURFACE_WATER;
        prime(chunk);

        assertEquals(
                45,
                InlandWaterChunkPostProcessor.fillChunk(
                        chunk, lake, (x, z) -> BED_Y, (x, z) -> x == 8));

        for (int y = 31; y <= SURFACE_Y; y++) {
            assertSource(chunk, 8, y, 8);
            assertTrue(
                    chunk.getBlockState(new BlockPos(9, y, 8)).isAir(),
                    "Unprotected shore must remain open");
            assertTrue(
                    chunk.getBlockState(new BlockPos(10, y, 8)).isAir(),
                    "Dry cave must not receive source water");
        }
        assertEquals(0, totalMarks(chunk));
        assertEquals(
                40,
                InlandWaterChunkPostProcessor.scheduleFluidUpdates(
                        chunk, lake, (x, z) -> BED_Y, (x, z) -> x == 8));
        assertEquals(
                1,
                marksAt(chunk, new BlockPos(8, 40, 8)),
                "Deep exposed face needs ordinary fluid propagation");
        assertEquals(1, marksAt(chunk, new BlockPos(8, SURFACE_Y, 8)));
        assertEquals(0, marksAt(chunk, new BlockPos(9, 40, 8)));
    }

    @Test
    void submergedVerticalFillStopsAtSolidOtherFluidAndCollisionBearingWaterloggedBarriers() {
        for (BlockState barrier :
                List.of(
                        Blocks.STONE.defaultBlockState(),
                        Blocks.LAVA.defaultBlockState(),
                        Blocks.MANGROVE_ROOTS
                                .defaultBlockState()
                                .setValue(BlockStateProperties.WATERLOGGED, true))) {
            ProtoChunk chunk = testChunk(new ChunkPos(0, 0));
            openBed(chunk, 8, 8, Blocks.CAVE_AIR.defaultBlockState());
            set(chunk, 8, 50, 8, barrier);
            prime(chunk);

            assertEquals(
                    20,
                    InlandWaterChunkPostProcessor.fillChunk(
                            chunk, SINGLE_LAKE, (x, z) -> BED_Y, (x, z) -> true));

            for (int y = 51; y <= SURFACE_Y; y++) {
                assertSource(chunk, 8, y, 8);
            }
            assertEquals(barrier, chunk.getBlockState(new BlockPos(8, 50, 8)));
            assertTrue(chunk.getBlockState(new BlockPos(8, 49, 8)).isAir());
            assertTrue(chunk.getBlockState(new BlockPos(8, 31, 8)).isAir());
        }
    }

    @Test
    void passableWaterloggedVegetationIsPreservedWhileItsVerticalWaterPathContinues() {
        ProtoChunk chunk = testChunk(new ChunkPos(0, 0));
        openBed(chunk, 8, 8, Blocks.CAVE_AIR.defaultBlockState());
        BlockState lichen =
                Blocks.GLOW_LICHEN
                        .defaultBlockState()
                        .setValue(BlockStateProperties.WATERLOGGED, true);
        set(chunk, 8, 55, 8, lichen);
        prime(chunk);

        assertEquals(
                39,
                InlandWaterChunkPostProcessor.fillChunk(
                        chunk, SINGLE_LAKE, (x, z) -> BED_Y, (x, z) -> true));

        assertEquals(lichen, chunk.getBlockState(new BlockPos(8, 55, 8)));
        assertSource(chunk, 8, 56, 8);
        assertSource(chunk, 8, 54, 8);
        assertSource(chunk, 8, 31, 8);
    }

    @Test
    void deepOwnedCornerUpdatesUseGlobalCoordinatesAndAreDeduplicated() {
        ProtoChunk chunk = testChunk(new ChunkPos(-3, 4));
        openBed(chunk, -48, 64, Blocks.CAVE_AIR.defaultBlockState());
        IntBinaryOperator lake =
                (x, z) ->
                        x == -48 && z == 64
                                ? SURFACE_Y
                                : InlandWaterChunkPostProcessor.NO_SURFACE_WATER;
        java.util.function.BiPredicate<Integer, Integer> interior =
                (x, z) -> {
                    assertEquals(-48, x);
                    assertEquals(64, z);
                    return true;
                };
        prime(chunk);
        InlandWaterChunkPostProcessor.fillChunk(chunk, lake, (x, z) -> BED_Y, interior);

        assertEquals(
                40,
                InlandWaterChunkPostProcessor.scheduleFluidUpdates(
                        chunk, lake, (x, z) -> BED_Y, interior));

        assertEquals(1, marksAt(chunk, new BlockPos(-48, 31, 64)));
        assertEquals(1, marksAt(chunk, new BlockPos(-48, SURFACE_Y, 64)));
        assertEquals(40, totalMarks(chunk));
    }

    @Test
    void interiorCertificatesCannotAuthorizeWaterAboveAnInvertedMappedHead() {
        ProtoChunk chunk = testChunk(new ChunkPos(0, 0));
        openBed(chunk, 8, 8, Blocks.AIR.defaultBlockState());
        prime(chunk);
        IntBinaryOperator invalidLake =
                (x, z) -> x == 8 && z == 8 ? 60 : InlandWaterChunkPostProcessor.NO_SURFACE_WATER;

        assertEquals(
                0,
                InlandWaterChunkPostProcessor.fillChunk(
                        chunk, invalidLake, (x, z) -> BED_Y, (x, z) -> true));
        assertEquals(
                0,
                InlandWaterChunkPostProcessor.scheduleFluidUpdates(
                        chunk, invalidLake, (x, z) -> BED_Y, (x, z) -> true));

        for (int y = 31; y <= SURFACE_Y; y++) {
            assertTrue(chunk.getBlockState(new BlockPos(8, y, 8)).isAir());
        }
        assertEquals(0, totalMarks(chunk));
    }

    @Test
    void requiredInteriorSourceFailuresPropagateInsteadOfInventingAClassification() {
        ProtoChunk chunk = testChunk(new ChunkPos(0, 0));
        IllegalStateException missing =
                new IllegalStateException("Required inland interior source unavailable");
        assertSame(
                missing,
                assertThrows(
                        IllegalStateException.class,
                        () ->
                                InlandWaterChunkPostProcessor.fillChunk(
                                        chunk,
                                        SINGLE_LAKE,
                                        (x, z) -> BED_Y,
                                        (x, z) -> {
                                            throw missing;
                                        })));
        assertSame(
                missing,
                assertThrows(
                        IllegalStateException.class,
                        () ->
                                InlandWaterChunkPostProcessor.scheduleFluidUpdates(
                                        chunk,
                                        SINGLE_LAKE,
                                        (x, z) -> BED_Y,
                                        (x, z) -> {
                                            throw missing;
                                        })));
    }

    private static ProtoChunk testChunk(ChunkPos chunkPos) {
        ProtoChunk chunk =
                new ProtoChunk(
                        chunkPos,
                        UpgradeData.EMPTY,
                        LevelHeightAccessor.create(0, 128),
                        testBiomeRegistry(),
                        null);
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

    private static void openBed(ProtoChunk chunk, int x, int z, BlockState air) {
        for (int y = 31; y <= BED_Y; y++) {
            set(chunk, x, y, z, air);
        }
    }

    private static void set(ProtoChunk chunk, int x, int y, int z, BlockState state) {
        chunk.setBlockState(new BlockPos(x, y, z), state, false);
    }

    private static void assertSource(ProtoChunk chunk, int x, int y, int z) {
        BlockState state = chunk.getBlockState(new BlockPos(x, y, z));
        assertTrue(
                state.is(Blocks.WATER) && state.getFluidState().isSource(),
                "Expected source at " + x + "," + y + "," + z);
    }

    private static void prime(ProtoChunk chunk) {
        Heightmap.primeHeightmaps(
                chunk,
                EnumSet.of(Heightmap.Types.WORLD_SURFACE_WG, Heightmap.Types.OCEAN_FLOOR_WG));
    }

    private static void prepareLighting(ProtoChunk chunk) {
        chunk.setLightEngine(
                new LevelLightEngine(
                        new net.minecraft.world.level.chunk.LightChunkGetter() {
                            @Override
                            public ProtoChunk getChunkForLighting(int x, int z) {
                                return chunk.getPos().x == x && chunk.getPos().z == z
                                        ? chunk
                                        : null;
                            }

                            @Override
                            public ProtoChunk getLevel() {
                                return chunk;
                            }
                        },
                        false,
                        false));
        chunk.initializeLightSources();
        chunk.setPersistedStatus(ChunkStatus.INITIALIZE_LIGHT);
    }

    private static int marksAt(ProtoChunk chunk, BlockPos pos) {
        var marks = chunk.getPostProcessing()[chunk.getSectionIndex(pos.getY())];
        if (marks == null) {
            return 0;
        }
        short packed = ProtoChunk.packOffsetCoordinates(pos);
        int count = 0;
        for (int index = 0; index < marks.size(); index++) {
            if (marks.getShort(index) == packed) {
                count++;
            }
        }
        return count;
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
}
