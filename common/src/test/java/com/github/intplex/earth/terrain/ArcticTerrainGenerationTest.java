package com.github.intplex.earth.terrain;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.github.intplex.earth.EarthGenConfig;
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
import net.minecraft.world.level.chunk.ProtoChunk;
import net.minecraft.world.level.chunk.UpgradeData;
import net.minecraft.world.level.levelgen.Aquifer;
import net.minecraft.world.level.levelgen.DensityFunction;
import net.minecraft.world.level.levelgen.DensityFunctions;
import net.minecraft.world.level.levelgen.Heightmap;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.EnumSet;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;

class ArcticTerrainGenerationTest {
    private static final int[][] OCEAN_COLUMNS =
            ArcticTerrainFixture.oceanColumns().toArray(int[][]::new);
    private static final int[][] LAND_COLUMNS =
            ArcticTerrainFixture.landColumns().toArray(int[][]::new);
    private static final int[] RECOVERED_LAND_COLUMN = ArcticTerrainFixture.recoveredLandColumn();
    @TempDir Path gameDirectory;

    @BeforeAll
    static void bootstrapBlockRegistries() {
        SharedConstants.tryDetectVersion();
        Bootstrap.bootStrap();
    }

    @AfterEach
    void closeRuntime() {
        TerrainServices.resetForTesting();
    }

    @Test
    void bundledRulesDriveTheSameArcticBedAndWaterInSnapshotsAndMinecraftBlocks() throws Exception {
        installOfflineSources();
        assertFalse(
                Files.exists(gameDirectory.resolve("config/bad_tile_recovery.geojson")),
                "Exercise the mod's bundled rules, without a preview-specific geometry override");

        var fluidPicker =
                EarthFluidPicker.create(
                        (x, y, z) ->
                                new Aquifer.FluidStatus(
                                        Integer.MIN_VALUE, Blocks.AIR.defaultBlockState()),
                        63,
                        Blocks.WATER.defaultBlockState(),
                        true);
        var density =
                new EarthSurfaceCavesDensityFunction(
                        DensityFunctions.constant(-1), DensityFunctions.constant(1));
        for (int[] column : OCEAN_COLUMNS) {
            int x = column[0], z = column[1];
            TerrainChunkView view = TerrainService.chunkViewAt(x, z);
            int bed = view.effectiveSolidTopY(x, z);
            assertTrue(view.oceanAt(x, z), "Reported offshore column must be accepted ocean");
            assertTrue(
                    bed < 62,
                    "Bundled recovery must leave room for water at the former zero-elevation plateau");
            assertEquals(bed, TerrainService.effectiveSolidTopYAtXZ(x, z));
            assertEquals(view.terrainY(x, z), TerrainService.terrainYAtXZ(x, z));
            assertEquals(
                    62,
                    MappedWaterPolicy.mappedWaterSurfaceY(bed, 63, view.oceanAt(x, z), false, 0));
            var atBed = new DensityFunction.SinglePointContext(x, bed, z);
            var aboveBed = new DensityFunction.SinglePointContext(x, bed + 1, z);
            assertTrue(density.compute(atBed) > 0);
            assertTrue(density.compute(aboveBed) < 0);
            assertTrue(TerrainService.envelopeDensityAtXYZ(atBed) > 0);
            assertTrue(TerrainService.envelopeDensityAtXYZ(aboveBed) < 0);
            assertTrue(fluidPicker.computeFluid(x, 62, z).at(62).is(Blocks.WATER));

            ProtoChunk chunk = oldSeaLevelPlateau(x, z);
            EarthTerrainEnvelopePostProcessor.enforceChunk(
                    chunk, 63, Blocks.WATER.defaultBlockState());
            assertTrue(chunk.getBlockState(new BlockPos(x, bed, z)).is(Blocks.STONE));
            for (int y = bed + 1; y <= 62; y++) {
                assertTrue(
                        chunk.getBlockState(new BlockPos(x, y, z)).is(Blocks.WATER),
                        "Place each predicted ocean block");
            }
            assertTrue(chunk.getBlockState(new BlockPos(x, 63, z)).isAir());
            assertEquals(62, chunk.getHeight(Heightmap.Types.WORLD_SURFACE_WG, x, z));
            assertEquals(bed, chunk.getHeight(Heightmap.Types.OCEAN_FLOOR_WG, x, z));
        }
        for (int[] column : LAND_COLUMNS) {
            int x = column[0], z = column[1];
            TerrainChunkView view = TerrainService.chunkViewAt(x, z);
            assertFalse(
                    view.oceanAt(x, z),
                    "Zero-metre land supplied by the coast mask must remain land");
            assertEquals(62, view.effectiveSolidTopY(x, z));
            assertEquals(
                    MappedWaterPolicy.NO_SURFACE_WATER,
                    MappedWaterPolicy.mappedWaterSurfaceY(
                            view.effectiveSolidTopY(x, z), 63, false, false, 0));
            assertTrue(density.compute(new DensityFunction.SinglePointContext(x, 62, z)) > 0);
            assertTrue(fluidPicker.computeFluid(x, 62, z).at(62).isAir());
            ProtoChunk chunk = oldSeaLevelPlateau(x, z);
            EarthTerrainEnvelopePostProcessor.enforceChunk(
                    chunk, 63, Blocks.WATER.defaultBlockState());
            assertTrue(chunk.getBlockState(new BlockPos(x, 62, z)).is(Blocks.STONE));
            assertTrue(chunk.getBlockState(new BlockPos(x, 63, z)).isAir());
        }
        int landX = RECOVERED_LAND_COLUMN[0], landZ = RECOVERED_LAND_COLUMN[1];
        TerrainChunkView recoveredLand = TerrainService.chunkViewAt(landX, landZ);
        int recoveredBed = EarthGenConfig.mapMetersToTerrainY(900.0);
        assertFalse(recoveredLand.oceanAt(landX, landZ));
        assertTrue(recoveredBed > 62);
        assertEquals(recoveredBed, recoveredLand.effectiveSolidTopY(landX, landZ));
        assertEquals(recoveredBed, TerrainService.effectiveSolidTopYAtXZ(landX, landZ));
        assertTrue(
                density.compute(new DensityFunction.SinglePointContext(landX, recoveredBed, landZ))
                        > 0);
        assertTrue(
                density.compute(
                                new DensityFunction.SinglePointContext(
                                        landX, recoveredBed + 1, landZ))
                        < 0);
        ProtoChunk recoveredChunk = solidColumn(landX, landZ, recoveredBed);
        EarthTerrainEnvelopePostProcessor.enforceChunk(
                recoveredChunk, 63, Blocks.WATER.defaultBlockState());
        assertTrue(
                recoveredChunk
                        .getBlockState(new BlockPos(landX, recoveredBed, landZ))
                        .is(Blocks.STONE));
        assertTrue(
                recoveredChunk.getBlockState(new BlockPos(landX, recoveredBed + 1, landZ)).isAir());
        TerrainChunkView ambiguous = TerrainService.chunkViewAt(0, 0);
        assertEquals(
                62,
                ambiguous.effectiveSolidTopY(0, 0),
                "Do not blindly lower ambiguous zero-metre inputs outside coast coverage");
        assertEquals(
                MappedWaterPolicy.NO_SURFACE_WATER,
                MappedWaterPolicy.mappedWaterSurfaceY(62, 63, ambiguous.oceanAt(0, 0), false, 0));
    }

    @Test
    void finerLandRecoveryRetainsDecodedSourceHashesAndTheWinningZoom() throws Exception {
        String previous = System.getProperty(TerrainSampleProvenance.ENABLE_PROPERTY);
        try (SourceInputInventory inventory =
                SourceInputInventory.start("arctic-land-generation")) {
            System.setProperty(TerrainSampleProvenance.ENABLE_PROPERTY, "true");
            installOfflineSources();
            int x = RECOVERED_LAND_COLUMN[0], z = RECOVERED_LAND_COLUMN[1];
            assertEquals(
                    EarthGenConfig.mapMetersToTerrainY(900), TerrainService.terrainYAtXZ(x, z));
            var trace =
                    EarthSamplingFacade.replayTerrainSample(
                            x, z, EarthSamplingFacade.LocalTileCaches.hotPathCaches());
            assertEquals("osm-land-elevation", trace.configuredOverride().reason());
            assertEquals(Integer.valueOf(10), trace.configuredOverride().sourceZoom());
            assertEquals(900.0, trace.effectiveMeters());
            assertTrue(
                    trace.fallbackPixels().stream()
                            .anyMatch(pixel -> pixel.zoom() == 9 && pixel.meters() == 0));
            assertTrue(
                    trace.fallbackPixels().stream()
                            .anyMatch(pixel -> pixel.zoom() == 10 && pixel.meters() == 900));
            assertTrue(
                    trace.fallbackPixels().stream()
                            .allMatch(pixel -> pixel.pngSha256().matches("[0-9a-f]{64}")));
            Set<Integer> observedZooms = new LinkedHashSet<>();
            for (var element : inventory.toJson().getAsJsonArray("records")) {
                var record = element.getAsJsonObject();
                if (!record.get("dataset").getAsString().equals("terrarium")) {
                    continue;
                }
                int zoom = record.get("zoom").getAsInt();
                if (zoom <= 8) {
                    continue;
                }
                observedZooms.add(zoom);
                assertFalse(record.getAsJsonArray("versions").isEmpty());
                for (var version : record.getAsJsonArray("versions")) {
                    assertTrue(
                            version.getAsJsonObject()
                                    .get("sha256")
                                    .getAsString()
                                    .matches("[0-9a-f]{64}"));
                }
            }
            assertTrue(observedZooms.containsAll(List.of(9, 10)));
        } finally {
            if (previous == null) {
                System.clearProperty(TerrainSampleProvenance.ENABLE_PROPERTY);
            } else {
                System.setProperty(TerrainSampleProvenance.ENABLE_PROPERTY, previous);
            }
        }
    }

    @Test
    void recoveredLandMeetsUnchangedPrimaryEdgesAndRecordsOnlyUsedAnchors() throws Exception {
        String previous = System.getProperty(TerrainSampleProvenance.ENABLE_PROPERTY);
        try {
            System.setProperty(TerrainSampleProvenance.ENABLE_PROPERTY, "true");
            installOfflineSources();
            int x = RECOVERED_LAND_COLUMN[0], z = RECOVERED_LAND_COLUMN[1];
            int primaryBed = EarthGenConfig.mapMetersToTerrainY(600);
            for (int[] point : new int[][] {{x + 13, z}, {x, z + 11}, {x + 13, z + 11}}) {
                assertEquals(
                        primaryBed,
                        TerrainService.effectiveSolidTopYAtXZ(point[0], point[1]),
                        "Recovered border must meet the retained primary elevation without a rectangular step");
                var trace =
                        EarthSamplingFacade.replayTerrainSample(
                                point[0],
                                point[1],
                                EarthSamplingFacade.LocalTileCaches.hotPathCaches());
                assertEquals("osm-land-elevation-seam", trace.configuredOverride().reason());
                assertEquals(600.0, trace.effectiveMeters(), 1e-8);
                assertTrue(
                        trace.fallbackPixels().stream()
                                .anyMatch(pixel -> pixel.stage().equals("land-boundary-primary")));
                assertTrue(
                        trace.fallbackPixels().size() <= 12,
                        "Rejected zero neighbours must not expand per-point provenance");
                ProtoChunk chunk = solidColumn(point[0], point[1], primaryBed);
                EarthTerrainEnvelopePostProcessor.enforceChunk(
                        chunk, 63, Blocks.WATER.defaultBlockState());
                assertTrue(
                        chunk.getBlockState(new BlockPos(point[0], primaryBed, point[1]))
                                .is(Blocks.STONE));
                assertTrue(
                        chunk.getBlockState(new BlockPos(point[0], primaryBed + 1, point[1]))
                                .isAir());
            }
            assertEquals(primaryBed, TerrainService.effectiveSolidTopYAtXZ(x + 14, z));
            assertEquals(primaryBed, TerrainService.effectiveSolidTopYAtXZ(x, z + 12));
            assertEquals(
                    EarthGenConfig.mapMetersToTerrainY(900),
                    TerrainService.effectiveSolidTopYAtXZ(x, z),
                    "The deeper interior keeps its observed finer-grid elevation");
            TerrainService.clearCaches();
            assertEquals(primaryBed, TerrainService.effectiveSolidTopYAtXZ(x, z + 11));
            assertEquals(primaryBed, TerrainService.effectiveSolidTopYAtXZ(x + 13, z));
        } finally {
            if (previous == null) {
                System.clearProperty(TerrainSampleProvenance.ENABLE_PROPERTY);
            } else {
                System.setProperty(TerrainSampleProvenance.ENABLE_PROPERTY, previous);
            }
        }
    }

    @Test
    void boundedNegativeLandGapRetainsSourceAnchorsAndAgreesAcrossChunkAndReplayQueries()
            throws Exception {
        String previous = System.getProperty(TerrainSampleProvenance.ENABLE_PROPERTY);
        try {
            System.setProperty(TerrainSampleProvenance.ENABLE_PROPERTY, "true");
            installOfflineSources();
            int[] point = ArcticTerrainFixture.negativeGapColumn();
            int x = point[0], z = point[1];
            int expected = EarthGenConfig.mapMetersToTerrainY(3248.82421875);
            assertEquals(132, expected);
            for (int dz = -3; dz <= 0; dz++) {
                TerrainChunkView view = TerrainService.chunkViewAt(x, z + dz);
                assertFalse(view.oceanAt(x, z + dz));
                assertEquals(expected, view.effectiveSolidTopY(x, z + dz));
            }
            var trace =
                    EarthSamplingFacade.replayTerrainSample(
                            x, z, EarthSamplingFacade.LocalTileCaches.hotPathCaches());
            assertEquals(-33.97265625, trace.rawMeters());
            assertEquals((3249.4375 + 4 * 3248.46484375) / 5.0, trace.effectiveMeters(), 1e-8);
            assertEquals("osm-land-elevation-gap", trace.configuredOverride().reason());
            assertEquals(Integer.valueOf(12), trace.configuredOverride().sourceZoom());
            assertTrue(trace.fallbackPixels().stream().anyMatch(pixel -> pixel.meters() == -30.0));
            assertTrue(
                    trace.fallbackPixels().stream()
                            .anyMatch(pixel -> pixel.zoom() == 10 && pixel.meters() > 0.0));
            assertTrue(
                    trace.fallbackPixels().stream()
                            .anyMatch(pixel -> pixel.zoom() == 12 && pixel.meters() > 0.0));
            assertTrue(
                    trace.fallbackPixels().stream()
                            .allMatch(pixel -> pixel.pngSha256().matches("[0-9a-f]{64}")));
            assertEquals(
                    132,
                    TerrainService.effectiveSolidTopYAtXZ(x + 1, z),
                    "The real reported neighbouring column already had positive zoom-ten support");
            TerrainService.clearCaches();
            for (int dz = 0; dz >= -3; dz--) {
                assertEquals(expected, TerrainService.effectiveSolidTopYAtXZ(x, z + dz));
            }
        } finally {
            if (previous == null) {
                System.clearProperty(TerrainSampleProvenance.ENABLE_PROPERTY);
            } else {
                System.setProperty(TerrainSampleProvenance.ENABLE_PROPERTY, previous);
            }
        }
    }

    private void installOfflineSources() throws IOException {
        ArcticTerrainFixture.install(gameDirectory);
    }

    private static ProtoChunk oldSeaLevelPlateau(int x, int z) {
        return solidColumn(x, z, 62);
    }

    private static ProtoChunk solidColumn(int x, int z, int top) {
        ProtoChunk chunk =
                new ProtoChunk(
                        new ChunkPos(Math.floorDiv(x, 16), Math.floorDiv(z, 16)),
                        UpgradeData.EMPTY,
                        LevelHeightAccessor.create(-64, 384),
                        biomeRegistry(),
                        null);
        BlockPos.MutableBlockPos position = new BlockPos.MutableBlockPos();
        for (int y = -64; y <= top; y++) {
            chunk.setBlockState(position.set(x, y, z), Blocks.STONE.defaultBlockState(), false);
        }
        Heightmap.primeHeightmaps(
                chunk,
                EnumSet.of(Heightmap.Types.WORLD_SURFACE_WG, Heightmap.Types.OCEAN_FLOOR_WG));
        return chunk;
    }

    private static Registry<Biome> biomeRegistry() {
        Biome biome =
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
        registry.register(Biomes.PLAINS, biome, RegistrationInfo.BUILT_IN);
        return registry.freeze();
    }
}
