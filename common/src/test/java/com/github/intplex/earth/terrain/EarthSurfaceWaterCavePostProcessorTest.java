package com.github.intplex.earth.terrain;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.mojang.serialization.Lifecycle;

import net.minecraft.SharedConstants;
import net.minecraft.core.BlockPos;
import net.minecraft.core.MappedRegistry;
import net.minecraft.core.RegistrationInfo;
import net.minecraft.core.Registry;
import net.minecraft.core.RegistryAccess;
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
import net.minecraft.world.level.chunk.PalettedContainerFactory;
import net.minecraft.world.level.chunk.ProtoChunk;
import net.minecraft.world.level.chunk.UpgradeData;
import net.minecraft.world.level.levelgen.Heightmap;

import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;

import java.util.EnumSet;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import java.util.concurrent.atomic.AtomicInteger;

class EarthSurfaceWaterCavePostProcessorTest {
    @BeforeAll
    static void bootstrapMinecraftRegistries() {
        SharedConstants.tryDetectVersion();
        Bootstrap.bootStrap();
    }

    @Test
    void floodsOnlyTheCaveConnectedToAValidOceanSurface() {
        ProtoChunk chunk =
                new ProtoChunk(
                        new ChunkPos(0, 0),
                        UpgradeData.EMPTY,
                        LevelHeightAccessor.create(0, 80),
                        PalettedContainerFactory.create(
                                new RegistryAccess.ImmutableRegistryAccess(
                                        List.of(testBiomeRegistry()))),
                        null);
        BlockPos.MutableBlockPos pos = new BlockPos.MutableBlockPos();

        for (int x = 0; x < 16; x++) {
            for (int z = 0; z < 16; z++) {
                for (int y = 0; y <= 60; y++) {
                    chunk.setBlockState(pos.set(x, y, z), Blocks.STONE.defaultBlockState(), 0);
                }
            }
        }

        // The left half is a shallow ocean with a level surface at Y=62.
        for (int x = 0; x < 8; x++) {
            for (int z = 0; z < 16; z++) {
                chunk.setBlockState(pos.set(x, 61, z), Blocks.WATER.defaultBlockState(), 0);
                chunk.setBlockState(pos.set(x, 62, z), Blocks.WATER.defaultBlockState(), 0);
            }
        }

        // A coastal ravine breaches that ocean and branches beneath land.
        for (int y = 20; y <= 70; y++) {
            chunk.setBlockState(pos.set(7, y, 8), Blocks.CAVE_AIR.defaultBlockState(), 0);
        }
        chunk.setBlockState(pos.set(7, 61, 8), Blocks.WATER.defaultBlockState(), 0);
        chunk.setBlockState(pos.set(7, 62, 8), Blocks.WATER.defaultBlockState(), 0);
        for (int x = 8; x <= 10; x++) {
            chunk.setBlockState(pos.set(x, 40, 8), Blocks.CAVE_AIR.defaultBlockState(), 0);
        }

        // These caves have no opening to surface water and must stay dry,
        // including the one directly beneath an ocean column.
        chunk.setBlockState(pos.set(2, 40, 12), Blocks.CAVE_AIR.defaultBlockState(), 0);
        chunk.setBlockState(pos.set(12, 40, 12), Blocks.CAVE_AIR.defaultBlockState(), 0);
        Heightmap.primeHeightmaps(
                chunk,
                EnumSet.of(Heightmap.Types.WORLD_SURFACE_WG, Heightmap.Types.OCEAN_FLOOR_WG));

        int filled =
                EarthSurfaceWaterCavePostProcessor.floodSurfaceConnectedCaves(
                        chunk,
                        Blocks.WATER.defaultBlockState(),
                        (x, z) -> x < 8 ? 62 : EarthSurfaceWaterCavePostProcessor.NO_SURFACE_WATER,
                        (x, z) -> 60);

        assertTrue(filled > 0);
        for (int y = 20; y <= 62; y++) {
            assertTrue(chunk.getBlockState(pos.set(7, y, 8)).is(Blocks.WATER));
        }
        assertTrue(chunk.getBlockState(pos.set(10, 40, 8)).is(Blocks.WATER));
        assertTrue(chunk.getBlockState(pos.set(2, 40, 12)).isAir());
        assertTrue(chunk.getBlockState(pos.set(12, 40, 12)).isAir());
        assertTrue(chunk.getBlockState(pos.set(7, 63, 8)).isAir());
        assertTrue(chunk.getBlockState(pos.set(8, 61, 8)).isAir());
        assertTrue(chunk.getBlockState(pos.set(7, 19, 8)).is(Blocks.STONE));
        assertEquals(62, chunk.getHeight(Heightmap.Types.WORLD_SURFACE_WG, 7, 8));
        assertEquals(19, chunk.getHeight(Heightmap.Types.OCEAN_FLOOR_WG, 7, 8));
    }

    @Test
    void preservesEveryMappedLakeSurfaceInsteadOfSpreadingTheHighestWaterHead() {
        ProtoChunk chunk =
                new ProtoChunk(
                        new ChunkPos(0, 0),
                        UpgradeData.EMPTY,
                        LevelHeightAccessor.create(0, 96),
                        PalettedContainerFactory.create(
                                new RegistryAccess.ImmutableRegistryAccess(
                                        List.of(testBiomeRegistry()))),
                        null);
        BlockPos.MutableBlockPos pos = new BlockPos.MutableBlockPos();

        for (int x = 0; x < 16; x++) {
            int surfaceY = x < 8 ? 60 : 55;
            for (int z = 0; z < 16; z++) {
                for (int y = 0; y <= 50; y++) {
                    chunk.setBlockState(pos.set(x, y, z), Blocks.STONE.defaultBlockState(), 0);
                }
                for (int y = 51; y <= surfaceY; y++) {
                    chunk.setBlockState(pos.set(x, y, z), Blocks.WATER.defaultBlockState(), 0);
                }
            }
        }

        // The cave is connected to both halves beneath the mapped lake bed.
        for (int y = 30; y <= 50; y++) {
            chunk.setBlockState(pos.set(7, y, 8), Blocks.CAVE_AIR.defaultBlockState(), 0);
        }
        for (int x = 8; x <= 10; x++) {
            chunk.setBlockState(pos.set(x, 40, 8), Blocks.CAVE_AIR.defaultBlockState(), 0);
        }
        Heightmap.primeHeightmaps(
                chunk,
                EnumSet.of(Heightmap.Types.WORLD_SURFACE_WG, Heightmap.Types.OCEAN_FLOOR_WG));

        EarthSurfaceWaterCavePostProcessor.floodSurfaceConnectedCaves(
                chunk, Blocks.WATER.defaultBlockState(), (x, z) -> x < 8 ? 60 : 55, (x, z) -> 50);

        assertTrue(chunk.getBlockState(pos.set(7, 30, 8)).is(Blocks.WATER));
        assertTrue(chunk.getBlockState(pos.set(10, 40, 8)).is(Blocks.WATER));
        assertTrue(chunk.getBlockState(pos.set(7, 60, 8)).is(Blocks.WATER));
        assertTrue(chunk.getBlockState(pos.set(8, 55, 8)).is(Blocks.WATER));
        for (int y = 56; y <= 60; y++) {
            assertTrue(chunk.getBlockState(pos.set(8, y, 8)).isAir());
        }
        assertEquals(60, chunk.getHeight(Heightmap.Types.WORLD_SURFACE_WG, 7, 8));
        assertEquals(55, chunk.getHeight(Heightmap.Types.WORLD_SURFACE_WG, 8, 8));
    }

    @Test
    void sourceHeadSurvivesALowDryRoofBeforeAnEnclosedRisingChamber() {
        ProtoChunk chunk = solidTestChunk();
        BlockPos.MutableBlockPos pos = new BlockPos.MutableBlockPos();
        addWaterWell(chunk, 4, 8);

        // An elevated lake at Y=90 connects through a tunnel under a dry valley
        // roof at Y=70 to a covered chamber under taller terrain at Y=100.
        chunk.setBlockState(pos.set(5, 50, 8), Blocks.CAVE_AIR.defaultBlockState(), 0);
        for (int y = 71; y < 128; y++) {
            chunk.setBlockState(pos.set(5, y, 8), Blocks.AIR.defaultBlockState(), 0);
        }
        for (int y = 50; y <= 95; y++) {
            chunk.setBlockState(pos.set(6, y, 8), Blocks.CAVE_AIR.defaultBlockState(), 0);
        }
        chunk.setBlockState(pos.set(12, 50, 12), Blocks.CAVE_AIR.defaultBlockState(), 0);
        primeHeightmaps(chunk);

        EarthSurfaceWaterCavePostProcessor.floodSurfaceConnectedCaves(
                chunk,
                Blocks.WATER.defaultBlockState(),
                (x, z) ->
                        x == 4 && z == 8 ? 90 : EarthSurfaceWaterCavePostProcessor.NO_SURFACE_WATER,
                (x, z) -> x == 4 && z == 8 ? 85 : x == 5 && z == 8 ? 70 : 100);

        assertTrue(
                chunk.getBlockState(pos.set(6, 90, 8)).is(Blocks.WATER),
                "A low enclosed transit roof must not lower the original lake head");
        assertTrue(
                chunk.getBlockState(pos.set(6, 91, 8)).isAir(),
                "Air above the source head stays dry");
        assertTrue(chunk.getBlockState(pos.set(5, 71, 8)).isAir(), "Exposed valley air stays dry");
        assertTrue(chunk.getBlockState(pos.set(12, 50, 12)).isAir(), "A sealed pocket stays dry");
        assertTrue(
                chunk.getBlockState(pos.set(6, 96, 8)).is(Blocks.STONE),
                "The chamber roof stays intact");
    }

    @Test
    void flowingWaterDoesNotBlockASurfaceConnectedPassage() {
        ProtoChunk chunk = solidTestChunk();
        BlockPos.MutableBlockPos pos = new BlockPos.MutableBlockPos();
        addWaterWell(chunk, 4, 8);
        BlockState flowingWater = Blocks.WATER.defaultBlockState().setValue(LiquidBlock.LEVEL, 1);
        assertFalse(flowingWater.getFluidState().isSource());
        chunk.setBlockState(pos.set(5, 50, 8), flowingWater, 0);
        chunk.setBlockState(pos.set(6, 50, 8), Blocks.CAVE_AIR.defaultBlockState(), 0);
        chunk.setBlockState(pos.set(4, 50, 7), Blocks.LAVA.defaultBlockState(), 0);
        chunk.setBlockState(pos.set(4, 50, 6), Blocks.CAVE_AIR.defaultBlockState(), 0);
        primeHeightmaps(chunk);

        EarthSurfaceWaterCavePostProcessor.floodSurfaceConnectedCaves(
                chunk,
                Blocks.WATER.defaultBlockState(),
                (x, z) ->
                        x == 4 && z == 8 ? 90 : EarthSurfaceWaterCavePostProcessor.NO_SURFACE_WATER,
                (x, z) -> x == 4 && z == 8 ? 85 : 100);

        assertTrue(
                chunk.getBlockState(pos.set(5, 50, 8)).getFluidState().isSource(),
                "Reached flowing water is normalized to the connected surface source");
        assertTrue(
                chunk.getBlockState(pos.set(6, 50, 8)).is(Blocks.WATER),
                "The air pocket beyond same-family flowing water is connected");
        assertTrue(
                chunk.getBlockState(pos.set(4, 50, 7)).is(Blocks.LAVA),
                "Preserve other fluid families");
        assertTrue(
                chunk.getBlockState(pos.set(4, 50, 6)).isAir(),
                "Lava must not connect a water repair");
    }

    @Test
    void schedulesReachedBoundaryWaterEvenWhenNoBlockNeededReplacement() {
        ProtoChunk chunk = solidTestChunk();
        BlockPos.MutableBlockPos pos = new BlockPos.MutableBlockPos();
        addWaterWell(chunk, 15, 8);
        primeHeightmaps(chunk);

        int filled =
                EarthSurfaceWaterCavePostProcessor.floodSurfaceConnectedCaves(
                        chunk,
                        Blocks.WATER.defaultBlockState(),
                        (x, z) ->
                                x == 15 && z == 8
                                        ? 90
                                        : EarthSurfaceWaterCavePostProcessor.NO_SURFACE_WATER,
                        (x, z) -> x == 15 && z == 8 ? 85 : 100);

        assertEquals(0, filled, "Already-source water does not count as a replacement");
        assertTrue(chunk.getBlockState(pos.set(15, 50, 8)).is(Blocks.WATER));
        var boundaryPostProcessing = chunk.getPostProcessing()[chunk.getSectionIndex(50)];
        assertTrue(
                boundaryPostProcessing != null
                        && boundaryPostProcessing.contains(
                                ProtoChunk.packOffsetCoordinates(pos.set(15, 50, 8))),
                "Existing connected boundary water still needs a vanilla cross-chunk fluid update");
    }

    @Test
    void schedulesAnInteriorWaterfallFrontierWithoutRaisingTheDryColumnCeiling() {
        ProtoChunk chunk = solidTestChunk();
        BlockPos.MutableBlockPos pos = new BlockPos.MutableBlockPos();
        addWaterWell(chunk, 4, 8);
        for (int y = 71; y < 128; y++) {
            chunk.setBlockState(pos.set(5, y, 8), Blocks.AIR.defaultBlockState(), 0);
        }
        primeHeightmaps(chunk);

        EarthSurfaceWaterCavePostProcessor.floodSurfaceConnectedCaves(
                chunk,
                Blocks.WATER.defaultBlockState(),
                (x, z) ->
                        x == 4 && z == 8 ? 90 : EarthSurfaceWaterCavePostProcessor.NO_SURFACE_WATER,
                (x, z) -> x == 4 && z == 8 ? 85 : x == 5 && z == 8 ? 70 : 100);

        assertTrue(
                chunk.getBlockState(pos.set(5, 80, 8)).isAir(),
                "The source repair must not flatten the lake into exposed lower-valley air");
        assertTrue(chunk.getBlockState(pos.set(4, 80, 8)).is(Blocks.WATER));
        var frontierPostProcessing = chunk.getPostProcessing()[chunk.getSectionIndex(80)];
        assertTrue(
                frontierPostProcessing != null
                        && frontierPostProcessing.contains(
                                ProtoChunk.packOffsetCoordinates(pos.set(4, 80, 8))),
                "Existing interior water beside an exposed lower column needs a normal fluid update");
        assertTrue(
                chunk.getBlockState(pos.set(4, 91, 8)).isAir(),
                "Air above the source head stays dry");
    }

    @Test
    void waterloggedFullCollisionBlockDoesNotOpenAHydraulicPassage() {
        ProtoChunk chunk = solidTestChunk();
        BlockPos.MutableBlockPos pos = new BlockPos.MutableBlockPos();
        addWaterWell(chunk, 4, 8);
        BlockState barrier =
                Blocks.MANGROVE_ROOTS
                        .defaultBlockState()
                        .setValue(BlockStateProperties.WATERLOGGED, true);
        assertTrue(barrier.isCollisionShapeFullBlock(chunk, pos.set(5, 50, 8)));
        assertFalse(barrier.getFluidState().isEmpty());
        chunk.setBlockState(pos.set(5, 50, 8), barrier, 0);
        chunk.setBlockState(pos.set(6, 50, 8), Blocks.CAVE_AIR.defaultBlockState(), 0);
        primeHeightmaps(chunk);

        EarthSurfaceWaterCavePostProcessor.floodSurfaceConnectedCaves(
                chunk,
                Blocks.WATER.defaultBlockState(),
                (x, z) ->
                        x == 4 && z == 8 ? 90 : EarthSurfaceWaterCavePostProcessor.NO_SURFACE_WATER,
                (x, z) -> x == 4 && z == 8 ? 85 : 100);

        assertEquals(
                barrier, chunk.getBlockState(pos.set(5, 50, 8)), "Preserve the waterlogged solid");
        assertTrue(
                chunk.getBlockState(pos.set(6, 50, 8)).isAir(),
                "A waterlogged full collision block must not connect a sealed air pocket");
    }

    @Test
    void flatDeepOceanNeedsNoBoundaryOrUpwardSurfaceUpdates() {
        ProtoChunk chunk = solidTestChunk();
        BlockPos.MutableBlockPos pos = new BlockPos.MutableBlockPos();
        for (int x = 0; x < 16; x++) {
            for (int z = 0; z < 16; z++) {
                for (int y = 11; y <= 62; y++) {
                    chunk.setBlockState(pos.set(x, y, z), Blocks.WATER.defaultBlockState(), 0);
                }
                for (int y = 63; y < 128; y++) {
                    chunk.setBlockState(pos.set(x, y, z), Blocks.AIR.defaultBlockState(), 0);
                }
            }
        }
        primeHeightmaps(chunk);

        int filled =
                EarthSurfaceWaterCavePostProcessor.floodSurfaceConnectedCaves(
                        chunk, Blocks.WATER.defaultBlockState(), (x, z) -> 62, (x, z) -> 10);

        assertEquals(0, filled);
        assertEquals(
                0,
                totalPostProcessingMarks(chunk),
                "An uninterrupted mapped ocean band and its upward air face need no new updates");
        assertTrue(chunk.getBlockState(pos.set(0, 62, 0)).is(Blocks.WATER));
        assertTrue(chunk.getBlockState(pos.set(8, 63, 8)).isAir());
    }

    @Test
    void schedulesPossiblePortalBelowAnOutsideWaterColumnFloor() {
        ProtoChunk chunk = solidTestChunk();
        addWaterWell(chunk, 15, 8);
        primeHeightmaps(chunk);

        EarthSurfaceWaterCavePostProcessor.floodSurfaceConnectedCaves(
                chunk,
                Blocks.WATER.defaultBlockState(),
                (x, z) ->
                        z == 8 && (x == 15 || x == 16)
                                ? 90
                                : EarthSurfaceWaterCavePostProcessor.NO_SURFACE_WATER,
                (x, z) -> z == 8 && x == 16 ? 80 : z == 8 && x == 15 ? 85 : 100);

        assertEquals(
                1,
                marksAt(chunk, new BlockPos(15, 50, 8)),
                "A neighbor below its mapped floor may contain a carved opening");
        assertEquals(
                1,
                marksAt(chunk, new BlockPos(15, 80, 8)),
                "The mapped floor itself is not a guaranteed water block");
        assertEquals(
                0,
                marksAt(chunk, new BlockPos(15, 81, 8)),
                "The neighbor's mapped surface-water band already supplies matching fluid");
        assertEquals(0, marksAt(chunk, new BlockPos(15, 90, 8)));
    }

    @Test
    void schedulesOnlyOutsideTheNeighborsGuaranteedLowerWaterBand() {
        ProtoChunk chunk = solidTestChunk();
        addWaterWell(chunk, 15, 8);
        primeHeightmaps(chunk);

        EarthSurfaceWaterCavePostProcessor.floodSurfaceConnectedCaves(
                chunk,
                Blocks.WATER.defaultBlockState(),
                (x, z) ->
                        z == 8 && x == 15
                                ? 90
                                : z == 8 && x == 16
                                        ? 70
                                        : EarthSurfaceWaterCavePostProcessor.NO_SURFACE_WATER,
                (x, z) -> z == 8 && x == 16 ? 50 : z == 8 && x == 15 ? 85 : 100);

        assertEquals(
                1,
                marksAt(chunk, new BlockPos(15, 80, 8)),
                "Water above the neighbor's lower mapped head needs a possible falling update");
        assertEquals(
                0,
                marksAt(chunk, new BlockPos(15, 60, 8)),
                "Skip matching water strictly above the floor and at or below the mapped head");
        assertEquals(
                1,
                marksAt(chunk, new BlockPos(15, 50, 8)),
                "A possible cave at or below the outside floor must not be skipped");
    }

    @Test
    void schedulesCornerFrontiersOnceWhenBothOutsideFacesNeedUpdates() {
        ProtoChunk chunk = solidTestChunk();
        addWaterWell(chunk, 15, 15);
        primeHeightmaps(chunk);

        EarthSurfaceWaterCavePostProcessor.floodSurfaceConnectedCaves(
                chunk,
                Blocks.WATER.defaultBlockState(),
                (x, z) ->
                        x == 15 && z == 15
                                ? 90
                                : EarthSurfaceWaterCavePostProcessor.NO_SURFACE_WATER,
                (x, z) -> x == 15 && z == 15 ? 85 : 100);

        assertEquals(
                1,
                marksAt(chunk, new BlockPos(15, 60, 15)),
                "Two exposed chunk faces must not duplicate the same fluid update");
        assertEquals(41, totalPostProcessingMarks(chunk), "Each reached well block is marked once");
    }

    @Test
    void outsideProfilesUseGlobalCoordinatesAndAtMostSixtyFourSamplesPerProbe() {
        ProtoChunk chunk = solidTestChunk(new ChunkPos(-3, 4));
        addWaterWell(chunk, 15, 0);
        primeHeightmaps(chunk);
        Set<BlockPos> sampledColumns = new HashSet<>();
        AtomicInteger outsideWaterCalls = new AtomicInteger();
        AtomicInteger outsideSolidCalls = new AtomicInteger();

        EarthSurfaceWaterCavePostProcessor.floodSurfaceConnectedCaves(
                chunk,
                Blocks.WATER.defaultBlockState(),
                (x, z) -> {
                    sampledColumns.add(new BlockPos(x, 0, z));
                    if (outsideChunk(chunk, x, z)) {
                        outsideWaterCalls.incrementAndGet();
                    }
                    return x == -33 && z == 64
                            ? 90
                            : EarthSurfaceWaterCavePostProcessor.NO_SURFACE_WATER;
                },
                (x, z) -> {
                    sampledColumns.add(new BlockPos(x, 0, z));
                    if (outsideChunk(chunk, x, z)) {
                        outsideSolidCalls.incrementAndGet();
                    }
                    return x == -33 && z == 64 ? 85 : 100;
                });

        assertTrue(
                sampledColumns.contains(new BlockPos(-32, 0, 64)),
                "Sample the east outside face in world coordinates");
        assertTrue(
                sampledColumns.contains(new BlockPos(-33, 0, 63)),
                "Sample the north outside face in world coordinates");
        assertTrue(
                outsideWaterCalls.get() <= 64 && outsideSolidCalls.get() <= 64,
                "Cache one mapped profile for each of the four 16-column faces, rather than probing every Y");
        assertEquals(
                1,
                marksAt(chunk, new BlockPos(-33, 60, 64)),
                "The negative-world corner is marked once");
    }

    @Test
    void invalidOutsideProfilesNeverSuppressAPossibleBoundaryUpdate() {
        int[][] invalidProfiles = {
            {EarthSurfaceWaterCavePostProcessor.NO_SURFACE_WATER, 10},
            {-1, 10},
            {128, 10},
            {90, Integer.MIN_VALUE},
            {90, 128}
        };
        for (int[] profile : invalidProfiles) {
            ProtoChunk chunk = solidTestChunk();
            addWaterWell(chunk, 15, 8);
            primeHeightmaps(chunk);

            EarthSurfaceWaterCavePostProcessor.floodSurfaceConnectedCaves(
                    chunk,
                    Blocks.WATER.defaultBlockState(),
                    (x, z) ->
                            z == 8 && x == 15
                                    ? 90
                                    : z == 8 && x == 16
                                            ? profile[0]
                                            : EarthSurfaceWaterCavePostProcessor.NO_SURFACE_WATER,
                    (x, z) -> z == 8 && x == 15 ? 85 : z == 8 && x == 16 ? profile[1] : 100);

            assertEquals(
                    1,
                    marksAt(chunk, new BlockPos(15, 60, 8)),
                    "Invalid outside water/floor profile must remain conservative: "
                            + profile[0]
                            + "/"
                            + profile[1]);
        }
    }

    @Test
    void nonWaterDefaultFluidDoesNotAssumeOutsideInlandWaterMatchesIt() {
        ProtoChunk chunk = solidTestChunk();
        addFluidWell(chunk, 15, 8, Blocks.LAVA.defaultBlockState());
        primeHeightmaps(chunk);

        int filled =
                EarthSurfaceWaterCavePostProcessor.floodSurfaceConnectedCaves(
                        chunk,
                        Blocks.LAVA.defaultBlockState(),
                        (x, z) ->
                                z == 8 && (x == 15 || x == 16)
                                        ? 90
                                        : EarthSurfaceWaterCavePostProcessor.NO_SURFACE_WATER,
                        (x, z) -> z == 8 && x == 16 ? 10 : z == 8 && x == 15 ? 85 : 100);

        assertEquals(0, filled);
        assertEquals(
                1,
                marksAt(chunk, new BlockPos(15, 60, 8)),
                "A mapped inland water band does not prove that a neighbor contains the custom default fluid");
        assertEquals(41, totalPostProcessingMarks(chunk));
    }

    @Test
    void sourceSamplingFailureFromAnOutsideProfileIsPropagated() {
        ProtoChunk chunk = solidTestChunk();
        addWaterWell(chunk, 15, 8);
        primeHeightmaps(chunk);
        IllegalStateException missingSource =
                new IllegalStateException("Required source sampling failed");

        IllegalStateException failure =
                assertThrows(
                        IllegalStateException.class,
                        () ->
                                EarthSurfaceWaterCavePostProcessor.floodSurfaceConnectedCaves(
                                        chunk,
                                        Blocks.WATER.defaultBlockState(),
                                        (x, z) -> {
                                            if (x == 16 && z == 8) {
                                                throw missingSource;
                                            }
                                            return x == 15 && z == 8
                                                    ? 90
                                                    : EarthSurfaceWaterCavePostProcessor
                                                            .NO_SURFACE_WATER;
                                        },
                                        (x, z) -> x == 15 && z == 8 ? 85 : 100));

        assertSame(
                missingSource, failure, "Numeric-profile safeguards must not hide source failures");
    }

    private static int totalPostProcessingMarks(ProtoChunk chunk) {
        int total = 0;
        for (var marks : chunk.getPostProcessing()) {
            if (marks != null) {
                total += marks.size();
            }
        }
        return total;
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

    private static boolean outsideChunk(ProtoChunk chunk, int x, int z) {
        int minX = chunk.getPos().getMinBlockX();
        int minZ = chunk.getPos().getMinBlockZ();
        return x < minX || x >= minX + 16 || z < minZ || z >= minZ + 16;
    }

    private static ProtoChunk solidTestChunk() {
        return solidTestChunk(new ChunkPos(0, 0));
    }

    private static ProtoChunk solidTestChunk(ChunkPos chunkPos) {
        ProtoChunk chunk =
                new ProtoChunk(
                        chunkPos,
                        UpgradeData.EMPTY,
                        LevelHeightAccessor.create(0, 128),
                        PalettedContainerFactory.create(
                                new RegistryAccess.ImmutableRegistryAccess(
                                        List.of(testBiomeRegistry()))),
                        null);
        BlockPos.MutableBlockPos pos = new BlockPos.MutableBlockPos();
        for (int x = 0; x < 16; x++) {
            for (int z = 0; z < 16; z++) {
                for (int y = 0; y <= 100; y++) {
                    chunk.setBlockState(
                            pos.set(chunkPos.getMinBlockX() + x, y, chunkPos.getMinBlockZ() + z),
                            Blocks.STONE.defaultBlockState(),
                            0);
                }
            }
        }
        return chunk;
    }

    private static void addWaterWell(ProtoChunk chunk, int x, int z) {
        addFluidWell(chunk, x, z, Blocks.WATER.defaultBlockState());
    }

    private static void addFluidWell(ProtoChunk chunk, int x, int z, BlockState fluid) {
        BlockPos.MutableBlockPos pos = new BlockPos.MutableBlockPos();
        x += chunk.getPos().getMinBlockX();
        z += chunk.getPos().getMinBlockZ();
        for (int y = 50; y <= 90; y++) {
            chunk.setBlockState(pos.set(x, y, z), fluid, 0);
        }
        for (int y = 91; y < 128; y++) {
            chunk.setBlockState(pos.set(x, y, z), Blocks.AIR.defaultBlockState(), 0);
        }
    }

    private static void primeHeightmaps(ProtoChunk chunk) {
        Heightmap.primeHeightmaps(
                chunk,
                EnumSet.of(Heightmap.Types.WORLD_SURFACE_WG, Heightmap.Types.OCEAN_FLOOR_WG));
    }

    private static Registry<Biome> testBiomeRegistry() {
        Biome plains =
                new Biome.BiomeBuilder()
                        .temperature(0.8F)
                        .downfall(0.4F)
                        .specialEffects(new BiomeSpecialEffects.Builder().waterColor(0).build())
                        .mobSpawnSettings(MobSpawnSettings.EMPTY)
                        .generationSettings(BiomeGenerationSettings.EMPTY)
                        .build();
        MappedRegistry<Biome> registry = new MappedRegistry<>(Registries.BIOME, Lifecycle.stable());
        registry.register(Biomes.PLAINS, plains, RegistrationInfo.BUILT_IN);
        return registry.freeze();
    }
}
