package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import org.junit.jupiter.api.Test;

import java.util.List;
import java.util.Map;

class WorldDiagnosticsTest {
    private static final WorldDiagnostics.Traits AIR =
            voxel("air", null, true, true, false, false, false, false, false, 0);
    private static final WorldDiagnostics.Traits STONE =
            voxel("stone", null, false, false, true, false, false, false, false, 0);
    private static final WorldDiagnostics.Traits WATER =
            voxel("water", "water", false, true, false, true, false, false, true, 8);
    private static final WorldDiagnostics.Traits LEAVES =
            voxel("oak_leaves", null, false, true, false, false, false, false, false, 0);
    private static final WorldDiagnostics.Traits LOG =
            voxel("oak_log", null, false, true, false, false, false, false, false, 0);
    private static final WorldDiagnostics.Traits ICE =
            voxel("ice", null, false, false, false, false, true, false, false, 0);

    @Test
    void representativeTreeRaisesVisibleHeightWithoutRaisingGround() {
        var c = scan(Map.of(2, STONE, 3, LOG, 4, LOG, 5, LEAVES));
        assertEquals(5, c.visibleY());
        assertEquals(2, c.groundY());
        assertEquals("minecraft:oak_leaves", c.visibleBlockId());
        assertEquals("minecraft:stone", c.groundBlockId());
        assertTrue(c.treeCover());
        assertEquals("dry-ground", c.surfaceWater());
        assertEquals(3, c.sampleY());
    }

    @Test
    void solidRoofPreventsBuriedWaterFromBecomingSurfaceWater() {
        var c = scan(Map.of(8, STONE, 4, WATER, 3, WATER, 2, STONE));
        assertEquals("dry-ground", c.surfaceWater());
        assertNull(c.waterTopY());
        assertNull(c.waterFloorY());
        assertEquals(8, c.groundY());
        assertEquals(1, c.fluidIntervals().size());
        assertEquals(3, c.fluidIntervals().getFirst().minY());
        assertEquals(5, c.fluidIntervals().getFirst().maxYExclusive());
    }

    @Test
    void waterloggedCoverAndGapAreRetainedWithoutClaimingContinuousWater() {
        var seagrass = voxel("seagrass", "water", false, true, false, true, false, true, true, 8);
        var c = scan(Map.of(6, WATER, 5, WATER, 4, seagrass, 2, STONE));
        assertEquals("open-water", c.surfaceWater());
        assertEquals(6, c.waterTopY());
        assertEquals(4, c.waterRunBottomY());
        assertEquals(2, c.waterFloorY());
        assertEquals(4, c.waterDepthVoxels());
        assertEquals(1, c.floorAirGaps());
        assertEquals(1, c.floorWaterloggedVoxels());
        assertEquals(6, c.sampleY());
        assertEquals(2, c.fluidIntervals().size());
        assertTrue(c.fluidIntervals().getLast().waterlogged());
        assertEquals(
                "waterlogged-cover", scan(Map.of(6, seagrass, 5, WATER, 4, STONE)).surfaceWater());
    }

    @Test
    void iceKeepsWaterTopSeparateFromVisibleIceVoxel() {
        var c = scan(Map.of(7, ICE, 6, ICE, 5, WATER, 4, WATER, 3, STONE));
        assertEquals(7, c.visibleY());
        assertEquals(7, c.iceY());
        assertEquals("ice-covered-water", c.surfaceWater());
        assertEquals(5, c.waterTopY());
        assertEquals(3, c.waterFloorY());
        assertEquals(5, c.sampleY());
        var dryIce = scan(Map.of(7, ICE, 6, STONE, 3, WATER));
        assertEquals("ice-without-selected-water", dryIce.surfaceWater());
        assertNull(dryIce.waterTopY());
    }

    @Test
    void unknownIsDistinctFromActualZeroHeightAndBuildLimitIsClamped() {
        var missing = scan(Map.of());
        assertTrue(missing.unknownGround());
        assertNull(missing.groundY());
        assertNull(missing.visibleY());
        assertEquals("unresolved", missing.surfaceWater());
        var zero = scan(Map.of(0, STONE));
        assertFalse(zero.unknownGround());
        assertEquals(0, zero.groundY());
        assertEquals(1, zero.sampleY());
        assertEquals(9, scan(Map.of(9, STONE)).sampleY());
    }

    @Test
    void sourceAmountAndOtherFluidInterruptionsRemainLossless() {
        var flowing =
                voxel("water", "flowing_water", false, true, false, true, false, false, false, 4);
        var lava = voxel("lava", "lava", false, true, false, false, false, false, true, 8);
        var c = scan(Map.of(7, WATER, 6, flowing, 5, lava, 4, STONE));
        assertEquals(3, c.fluidIntervals().size());
        assertTrue(c.fluidIntervals().getFirst().source());
        assertFalse(c.fluidIntervals().get(1).source());
        assertEquals(4, c.fluidIntervals().get(1).amount());
        assertEquals(1, c.floorOtherFluidVoxels());
        assertEquals(6, c.waterRunBottomY());
        assertEquals(4, c.waterFloorY());
    }

    @Test
    void stablePaletteUsesNamespacedIdAndDoesNotDependOnEncounterOrder() {
        String forest = WorldDiagnostics.biomeColor("minecraft:forest");
        assertTrue(forest.matches("#[0-9a-f]{6}"));
        assertNotEquals(forest, WorldDiagnostics.biomeColor("minecraft:desert"));
        assertEquals(forest, WorldDiagnostics.biomeColor("minecraft:forest"));
        assertNotEquals(forest, WorldDiagnostics.biomeColor("other:forest"));
    }

    @Test
    void coverPolicyExplicitlySkipsVanillaCanopySnowAndPlants() {
        for (String id :
                new String[] {
                    "oak_log",
                    "stripped_birch_log",
                    "oak_leaves",
                    "mangrove_roots",
                    "bamboo",
                    "snow",
                    "snow_block",
                    "tall_seagrass",
                    "cactus"
                }) {
            assertTrue(WorldDiagnostics.vanillaCover(id), id);
        }
        for (String id :
                new String[] {
                    "grass_block", "stone", "gravel", "sand", "packed_mud", "terracotta"
                }) {
            assertFalse(WorldDiagnostics.vanillaCover(id), id);
        }
    }

    @Test
    void vegetationCountsAboveGroundWhileLegacyTreeCoverStillSeesBuriedLogs() {
        var policy =
                VegetationDiagnostics.policy(
                        Map.of(
                                "minecraft:leaves",
                                List.of("minecraft:oak_leaves"),
                                "minecraft:logs",
                                List.of("minecraft:oak_log")));
        var accumulator = new VegetationDiagnostics.Accumulator(policy);
        var observed = new WorldDiagnostics.ColumnScan(0, 10, accumulator);
        var ordinary = new WorldDiagnostics.ColumnScan(0, 10);
        for (int y = 9; y >= 0; y--) {
            var voxel = Map.of(7, STONE, 3, LOG, 2, LEAVES).getOrDefault(y, AIR);
            observed.accept(y, voxel);
            ordinary.accept(y, voxel);
        }
        var c = observed.finish(0, 0, "minecraft:forest", observed.sampleY(), false, false);
        assertEquals(
                ordinary.finish(0, 0, "minecraft:forest", ordinary.sampleY(), false, false), c);
        assertTrue(c.treeCover());
        assertEquals(7, c.groundY());
        assertEquals(0, accumulator.finish(c).categories().get("leaves").voxelCount());
        assertEquals(0, accumulator.finish(c).categories().get("woody").voxelCount());
    }

    @Test
    void missingFullChunkFailsExtractionInsteadOfInventingBareGround() {
        var failure =
                assertThrows(
                        IllegalStateException.class,
                        () -> WorldDiagnostics.requireFull(null, -1, -513));
        assertTrue(failure.getMessage().contains("successful FULL chunk"));
    }

    @Test
    void absentNeighborPairsRemainUnavailableAndCannotPassContinuityAssertions() {
        var bounds = new RegionBounds(0, 0, 1, 1, 0, 8, .5, .5, "test");
        var snapshot =
                new WorldDiagnostics.Snapshot(
                        bounds,
                        0,
                        10,
                        1,
                        1,
                        0,
                        List.of(column(0, 0, true)),
                        Map.of(),
                        new byte[0],
                        List.of());
        JsonObject measurements = WorldDiagnostics.measurements(snapshot);
        assertEquals(0, measurements.get("measuredNeighborGroundPairs").getAsInt());
        assertEquals(0, measurements.get("measuredChunkBoundaryGroundPairs").getAsInt());
        assertTrue(measurements.get("maxNeighborGroundStep").isJsonNull());
        assertTrue(measurements.get("maxChunkBoundaryGroundStep").isJsonNull());
        JsonObject diagnostics = new JsonObject();
        diagnostics.add("measurements", measurements);
        JsonArray assertions = new JsonArray();
        RegionMeasurements.evaluate(
                JsonParser.parseString("[{kind:'neighbor-ground-step',maxStep:0}]")
                        .getAsJsonArray(),
                diagnostics,
                assertions);
        assertEquals("failed", assertions.get(0).getAsJsonObject().get("status").getAsString());
        assertTrue(assertions.get(0).getAsJsonObject().get("observed").isJsonNull());
    }

    @Test
    void measuredFlatGroundIsZeroButUnknownGroundAndMissingChunkBoundariesAreUnavailable() {
        var bounds = new RegionBounds(14, 0, 17, 1, 0, 8, 15.5, .5, "test");
        var snapshot =
                new WorldDiagnostics.Snapshot(
                        bounds,
                        0,
                        10,
                        1,
                        1,
                        0,
                        List.of(column(14, 0, true), column(15, 0, true), column(16, 0, false)),
                        Map.of(),
                        new byte[0],
                        List.of());
        JsonObject measurements = WorldDiagnostics.measurements(snapshot);
        assertEquals(1, measurements.get("measuredNeighborGroundPairs").getAsInt());
        assertEquals(0, measurements.get("maxNeighborGroundStep").getAsInt());
        assertEquals(0, measurements.get("measuredChunkBoundaryGroundPairs").getAsInt());
        assertTrue(measurements.get("maxChunkBoundaryGroundStep").isJsonNull());
        snapshot =
                new WorldDiagnostics.Snapshot(
                        bounds,
                        0,
                        10,
                        1,
                        1,
                        0,
                        List.of(column(14, 0, false), column(15, 0, false), column(16, 0, false)),
                        Map.of(),
                        new byte[0],
                        List.of());
        assertTrue(
                WorldDiagnostics.measurements(snapshot).get("maxNeighborGroundStep").isJsonNull());
    }

    private static WorldDiagnostics.Column column(int x, int z, boolean knownGround) {
        var scan = new WorldDiagnostics.ColumnScan(0, 10);
        for (int y = 9; y >= 0; y--) {
            scan.accept(y, knownGround && y == 2 ? STONE : AIR);
        }
        return scan.finish(x, z, "minecraft:forest", scan.sampleY(), false, false);
    }

    private static WorldDiagnostics.Column scan(Map<Integer, WorldDiagnostics.Traits> voxels) {
        var scan = new WorldDiagnostics.ColumnScan(0, 10);
        for (int y = 9; y >= 0; y--) {
            scan.accept(y, voxels.getOrDefault(y, AIR));
        }
        return scan.finish(-1, -513, "minecraft:forest", scan.sampleY(), false, false);
    }

    private static WorldDiagnostics.Traits voxel(
            String block,
            String fluid,
            boolean air,
            boolean cover,
            boolean ground,
            boolean water,
            boolean ice,
            boolean waterlogged,
            boolean source,
            int amount) {
        return new WorldDiagnostics.Traits(
                "minecraft:" + block,
                fluid == null ? null : "minecraft:" + fluid,
                air,
                cover,
                ground,
                water,
                ice,
                waterlogged,
                source,
                amount);
    }
}
