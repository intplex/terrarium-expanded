package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.Map;
import java.util.zip.GZIPInputStream;

class VegetationDiagnosticsTest {
    private static final WorldDiagnostics.Traits AIR =
            voxel("air", true, true, false, false, false);
    private static final WorldDiagnostics.Traits STONE =
            voxel("stone", false, false, true, false, false);
    private static final WorldDiagnostics.Traits LEAVES =
            voxel("oak_leaves", false, true, false, false, false);
    private static final WorldDiagnostics.Traits LOG =
            voxel("oak_log", false, true, false, false, false);
    private static final VegetationDiagnostics.Policy POLICY =
            VegetationDiagnostics.policy(
                    Map.of(
                            "minecraft:leaves",
                            List.of(
                                    "minecraft:oak_leaves",
                                    "minecraft:snow",
                                    "minecraft:dirt",
                                    "minecraft:ice"),
                            "minecraft:logs",
                            List.of("minecraft:oak_log"),
                            "minecraft:flowers",
                            List.of("minecraft:oak_leaves")));

    @Test
    void explicitPlantsMatchTheSupportedMinecraftVersion() {
        assertEquals("1.21.1", POLICY.minecraftVersion());
        var plants = POLICY.explicitBlockIds().get("land-plants");
        assertTrue(plants.contains("minecraft:short_grass"));
        assertFalse(plants.contains("minecraft:pale_moss_carpet"));
        assertFalse(plants.contains("minecraft:firefly_bush"));
    }

    @Test
    void leavesAboveLogsRetainBothCategoriesAndSnowDoesNotRaiseCanopy() {
        var snow = voxel("snow", false, true, false, false, false);
        var c = scan(Map.of(8, snow, 7, LEAVES, 6, LEAVES, 5, LOG, 4, LOG, 2, STONE));
        assertEquals(8, c.visibleY());
        assertEquals(2, c.groundY());
        assertEquals(7, c.categories().get("leaves").highestY());
        assertEquals("minecraft:oak_leaves", c.categories().get("leaves").highestBlockId());
        assertEquals(2, c.categories().get("leaves").voxelCount());
        assertEquals(2, c.categories().get("woody").voxelCount());
        assertEquals("leaves", c.highestPlantCategory());
        assertEquals(5, c.canopyHeight());
        assertFalse(c.unmatchedCover().containsKey("minecraft:snow"));
        assertEquals(2, c.categories().get("flowers").voxelCount());
    }

    @Test
    void waterloggingCountsUniquePlantVoxelsDespiteOverlappingTags() {
        var wetLeaves = voxel("oak_leaves", false, true, false, true, false);
        var wetGrass = voxel("seagrass", false, true, false, true, false);
        var water = voxel("water", false, true, false, true, false);
        var c = scan(Map.of(7, wetLeaves, 6, water, 5, wetGrass, 2, STONE));
        assertEquals(2, c.waterloggedVoxels());
        assertEquals(1, c.categories().get("leaves").waterloggedVoxels());
        assertEquals(1, c.categories().get("flowers").waterloggedVoxels());
        assertEquals(1, c.categories().get("aquatic-plants").waterloggedVoxels());
        assertTrue(c.unmatchedCover().isEmpty());
    }

    @Test
    void bareGroundHasZeroCountsAndMissingGroundHasUnavailableAboveGroundMetrics() {
        var bare = scan(Map.of(0, STONE));
        assertFalse(bare.unknownGround());
        assertNull(bare.highestPlantCategory());
        assertEquals(0, bare.waterloggedVoxels());
        assertTrue(
                bare.categories().values().stream()
                        .allMatch(category -> category.voxelCount() == 0));
        var missing = scan(Map.of(7, LEAVES));
        assertTrue(missing.unknownGround());
        assertEquals(7, missing.visibleY());
        assertNull(missing.categories());
        assertNull(missing.canopyHeight());
        assertNull(missing.unmatchedCover());
        assertNull(missing.waterloggedVoxels());
        assertNull(missing.highestPlantCategory());
        var columns =
                List.of(scan(Map.of(7, LEAVES, 2, STONE)), bare, scan(Map.of(2, STONE)), missing);
        long known = columns.stream().filter(column -> !column.unknownGround()).count();
        long leaves =
                columns.stream()
                        .filter(column ->
                                !column.unknownGround()
                                        && column.categories().get("leaves").voxelCount() > 0)
                        .count();
        assertEquals(3, known);
        assertEquals(1, leaves);
        assertEquals(1.0 / 3, (double) leaves / known);
    }

    @Test
    void unknownCoverIsRetainedAndExcludedSoilIceAndSnowCannotBecomePlants() {
        var modCover =
                new WorldDiagnostics.Traits(
                        "other:plant", null, false, true, false, false, false, false, false, 0);
        var c =
                scan(
                        Map.of(
                                8,
                                modCover,
                                7,
                                modCover,
                                6,
                                voxel("ice", false, false, false, false, true),
                                5,
                                voxel("dirt", false, true, false, false, false),
                                2,
                                STONE));
        assertEquals(
                new VegetationDiagnostics.Unmatched(8, 2), c.unmatchedCover().get("other:plant"));
        assertTrue(
                c.categories().values().stream().allMatch(category -> category.voxelCount() == 0));
        assertEquals(List.of("minecraft:oak_leaves"), POLICY.resolvedBlockIds().get("leaves"));
    }

    @Test
    void immutableSnapshotEncodingRetainsExactRowsAndMetadata(@TempDir Path run) throws Exception {
        var bounds = new RegionBounds(-1, -513, 0, -512, 0, 8, -.5, -512.5, "test");
        var c = scan(Map.of(7, LEAVES, 2, STONE));
        var snapshot =
                new VegetationDiagnostics.Snapshot(bounds, 0, 10, 21, 41, POLICY, List.of(c));
        JsonObject metadata = VegetationDiagnostics.write(snapshot, run);
        Path file = run.resolve("verification/vegetation/columns.json.gz");
        assertEquals(
                FoundationFiles.sha256(file),
                metadata.getAsJsonObject("columns").get("sha256").getAsString());
        assertEquals(
                Files.size(file), metadata.getAsJsonObject("columns").get("bytes").getAsLong());
        try (var reader =
                new InputStreamReader(
                        new GZIPInputStream(Files.newInputStream(file)), StandardCharsets.UTF_8)) {
            var raw = JsonParser.parseReader(reader).getAsJsonObject();
            assertEquals("vegetation-columns-v1", raw.get("kind").getAsString());
            assertEquals("server-post-tick-after-full-v1", raw.get("phase").getAsString());
            assertEquals(
                    -1, raw.getAsJsonArray("columns").get(0).getAsJsonObject().get("x").getAsInt());
            assertEquals(
                    7,
                    raw.getAsJsonArray("columns")
                            .get(0)
                            .getAsJsonObject()
                            .getAsJsonObject("categories")
                            .getAsJsonObject("leaves")
                            .get("highestY")
                            .getAsInt());
        }
        assertThrows(UnsupportedOperationException.class, () -> snapshot.columns().clear());
        assertThrows(UnsupportedOperationException.class, () -> c.categories().clear());
        assertThrows(java.io.IOException.class, () -> VegetationDiagnostics.write(snapshot, run));
        assertFalse(Files.exists(run.resolve("verification/vegetation/columns.json.gz.partial")));
    }

    @Test
    void boundsAndVoxelBudgetsAreCheckedBeforeAllocation() {
        JsonObject bounds = new JsonObject();
        bounds.addProperty("minX", -16);
        bounds.addProperty("minZ", -16);
        bounds.addProperty("maxXExclusive", 16);
        bounds.addProperty("maxZExclusive", 16);
        assertEquals(
                new VegetationDiagnostics.Costs(1024, 393216),
                VegetationDiagnostics.costs(bounds, -64, 320));
        bounds.addProperty("maxXExclusive", 496);
        bounds.addProperty("maxZExclusive", 496);
        assertThrows(
                IllegalArgumentException.class,
                () -> VegetationDiagnostics.costs(bounds, -64, 320));
        assertThrows(
                IllegalArgumentException.class,
                () -> VegetationDiagnostics.costs(bounds, 320, 320));
    }

    @Test
    void resolvedExclusionsOverrideDataPackTagOverlap() {
        var policy =
                VegetationDiagnostics.policy(
                        Map.of(
                                "minecraft:leaves",
                                List.of("other:icy_leaves", "minecraft:oak_leaves")),
                        List.of("other:icy_leaves"));
        assertTrue(policy.excludedBlockIds().contains("other:icy_leaves"));
        assertFalse(policy.resolvedBlockIds().get("leaves").contains("other:icy_leaves"));
        assertTrue(policy.tagBlockIds().get("minecraft:leaves").contains("other:icy_leaves"));
    }

    private static VegetationDiagnostics.Column scan(Map<Integer, WorldDiagnostics.Traits> voxels) {
        var plants = new VegetationDiagnostics.Accumulator(POLICY);
        var scan = new WorldDiagnostics.ColumnScan(0, 10, plants);
        for (int y = 9; y >= 0; y--) {
            scan.accept(y, voxels.getOrDefault(y, AIR));
        }
        return plants.finish(
                scan.finish(-1, -513, "minecraft:forest", scan.sampleY(), false, false));
    }

    private static WorldDiagnostics.Traits voxel(
            String name,
            boolean air,
            boolean cover,
            boolean ground,
            boolean waterlogged,
            boolean ice) {
        return new WorldDiagnostics.Traits(
                "minecraft:" + name,
                waterlogged ? "minecraft:water" : null,
                air,
                cover,
                ground,
                waterlogged,
                ice,
                waterlogged,
                waterlogged,
                waterlogged ? 8 : 0);
    }
}
