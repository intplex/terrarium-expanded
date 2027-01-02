package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.Random;
import java.util.zip.GZIPInputStream;

class CaveVolumeTest {
    @TempDir Path temporary;

    @Test
    void fullHeightAndDeclaredHaloAreIncludedInPreflightBeforeAllocation() {
        JsonObject observed = bounds(-48, -48, 48, 48);
        var costs = WorldDiagnostics.caveCosts(observed, -64, 320);
        assertEquals(9216, costs.columns());
        assertEquals(3_538_944, costs.voxels());
        assertEquals(costs.voxels() * 32, costs.queueBytes());
        assertEquals(costs.voxels() * 64 + costs.columns() * 1024, costs.decodedBytes());
        assertThrows(
                IllegalArgumentException.class,
                () -> WorldDiagnostics.caveCosts(bounds(-48, -48, 80, 80), -64, 320));
        assertThrows(
                IllegalArgumentException.class,
                () -> WorldDiagnostics.caveCosts(bounds(0, 0, 0, 16), -64, 320));
        assertThrows(
                IllegalArgumentException.class, () -> WorldDiagnostics.caveCosts(observed, 10, 10));
    }

    @Test
    void preflightReceiptCannotShrinkHaloOrRaiseBudgets() {
        JsonObject request = request();
        CaveDrainageProbe.validatePlan(request);
        JsonObject wrongHalo = request.deepCopy();
        wrongHalo
                .getAsJsonObject("caves")
                .getAsJsonObject("observedBounds")
                .addProperty("minX", -32);
        assertThrows(
                IllegalArgumentException.class, () -> CaveDrainageProbe.validatePlan(wrongHalo));
        JsonObject wrongCost = request.deepCopy();
        wrongCost.getAsJsonObject("caves").addProperty("voxelCount", 1);
        assertThrows(
                IllegalArgumentException.class, () -> CaveDrainageProbe.validatePlan(wrongCost));
        JsonObject raised = request.deepCopy();
        raised.getAsJsonObject("caves")
                .getAsJsonObject("limits")
                .addProperty("maxVoxels", Long.MAX_VALUE);
        assertThrows(IllegalArgumentException.class, () -> CaveDrainageProbe.validatePlan(raised));
    }

    @Test
    void negativeColumnsUseContainingChunkRatherThanTruncation() {
        JsonObject request = request();
        request.add("blockBounds", bounds(-1, 0, 1, 1));
        request.addProperty("haloChunks", 0);
        JsonObject plan = plan(bounds(-1, 0, 1, 1), bounds(-16, 0, 16, 16), 0, -64, 320);
        request.add("caves", plan);
        CaveDrainageProbe.validatePlan(request);
        plan.getAsJsonObject("observedBounds").addProperty("minX", 0);
        assertThrows(IllegalArgumentException.class, () -> CaveDrainageProbe.validatePlan(request));
    }

    @Test
    void waterloggedBlocksAndPartialOrUnknownCollisionsRemainDistinct() {
        assertEquals("air", state("air", true, null, false, "empty").category());
        assertEquals("plain-water", state("water", false, "water", true, "empty").category());
        var logged = state("oak_slab", false, "water", true, "partial");
        assertEquals("waterlogged", logged.category());
        assertEquals("waterlogged", state("seagrass", false, "water", true, "empty").category());
        assertEquals("other-fluid", state("lava", false, "lava", false, "empty").category());
        assertEquals("solid", state("stone", false, null, false, "full").category());
        assertEquals("uncertain", state("oak_slab", false, null, false, "partial").category());
        assertEquals("uncertain", state("stone", false, null, false, "unknown").category());
        assertEquals("partial", logged.collision());
        assertEquals(8, logged.amount());
        assertTrue(logged.source());
    }

    @Test
    void runsReplayEveryStateAndRejectUnobservedHeights() {
        Random random = new Random(2213);
        int[] states = new int[384];
        var runs = new WorldDiagnostics.CaveRuns(-64, 320);
        for (int y = -64; y < 320; y++) {
            states[y + 64] = random.nextInt(4);
            runs.accept(y, states[y + 64]);
        }
        int[] encoded = runs.finish();
        int seen = 0;
        for (int i = 0; i < encoded.length; i += 3) {
            assertEquals(-64 + seen, encoded[i]);
            for (int y = encoded[i]; y < encoded[i + 1]; y++) {
                assertEquals(states[y + 64], encoded[i + 2]);
                seen++;
            }
            if (i > 0) {
                assertNotEquals(encoded[i - 1], encoded[i + 2]);
            }
        }
        assertEquals(384, seen);
        var incomplete = new WorldDiagnostics.CaveRuns(-2, 2);
        incomplete.accept(-2, 0);
        assertThrows(IllegalStateException.class, incomplete::finish);
        assertThrows(IllegalArgumentException.class, () -> incomplete.accept(0, 0));
    }

    @Test
    void coordinatorEncodingRetainsImmutableFullRunsAndDigestAcrossNegativeChunkPlane()
            throws Exception {
        var mapped =
                new TerrainInvestigationEvidence.MappedColumn(
                        3, 3, false, false, "RIVER", 5, 5, 5, true);
        int[] mutable = {-2, 3, 0, 3, 5, 1, 5, 6, 2};
        JsonObject originalBounds = bounds(-1, 0, 1, 1);
        var snapshot =
                new WorldDiagnostics.CaveSnapshot(
                        originalBounds,
                        originalBounds,
                        0,
                        -2,
                        6,
                        123,
                        456L,
                        List.of(
                                state("air", true, null, false, "empty"),
                                state("water", false, "water", true, "empty"),
                                state("stone", false, null, false, "full")),
                        List.of(
                                new WorldDiagnostics.CaveColumn(-1, 0, mapped, mutable),
                                new WorldDiagnostics.CaveColumn(0, 0, mapped, mutable)));
        mutable[0] = -999;
        originalBounds.addProperty("minX", -999);
        snapshot.interior().addProperty("minX", -999);
        snapshot.columns().getFirst().runs()[0] = -999;
        JsonObject evidence = WorldDiagnostics.writeCaves(snapshot, temporary);
        JsonObject reference = evidence.getAsJsonObject("volume");
        Path output = temporary.resolve(reference.get("path").getAsString());
        assertEquals(FoundationFiles.sha256(output), reference.get("sha256").getAsString());
        byte[] decoded;
        try (var gzip = new GZIPInputStream(Files.newInputStream(output))) {
            decoded = gzip.readAllBytes();
        }
        assertEquals(decoded.length, reference.get("decodedBytes").getAsInt());
        JsonObject volume =
                JsonParser.parseString(new String(decoded, StandardCharsets.UTF_8))
                        .getAsJsonObject();
        assertEquals("cave-volume-v1", volume.get("kind").getAsString());
        assertEquals(-1, volume.getAsJsonObject("blockBounds").get("minX").getAsInt());
        assertEquals(123, volume.get("tick").getAsInt());
        assertEquals(456L, volume.get("gameTime").getAsLong());
        assertEquals(16, volume.get("voxelCount").getAsInt());
        assertEquals(2, volume.getAsJsonArray("columns").size());
        assertEquals(
                -2,
                volume.getAsJsonArray("columns")
                        .get(0)
                        .getAsJsonObject()
                        .getAsJsonArray("runs")
                        .get(0)
                        .getAsJsonArray()
                        .get(0)
                        .getAsInt());
        assertThrows(
                java.io.IOException.class, () -> WorldDiagnostics.writeCaves(snapshot, temporary));
    }

    private static WorldDiagnostics.CaveState state(
            String block, boolean air, String fluid, boolean water, String collision) {
        return WorldDiagnostics.caveState(
                "minecraft:" + block,
                "Block{minecraft:" + block + "}",
                fluid == null ? "minecraft:empty" : "minecraft:" + fluid,
                air,
                water,
                fluid != null,
                fluid == null ? 0 : 8,
                collision);
    }

    private static JsonObject request() {
        JsonObject request = new JsonObject();
        JsonObject interior = bounds(-5, -3, 5, 4);
        request.add("blockBounds", interior);
        request.addProperty("haloChunks", 2);
        request.add("caves", plan(interior, bounds(-48, -48, 48, 48), 2, -64, 320));
        return request;
    }

    private static JsonObject plan(
            JsonObject interior, JsonObject observed, int halo, int minY, int maxY) {
        var costs = WorldDiagnostics.caveCosts(observed, minY, maxY);
        JsonObject plan = new JsonObject();
        plan.add("blockBounds", interior.deepCopy());
        plan.add("observedBounds", observed);
        plan.addProperty("haloChunks", halo);
        plan.addProperty("minY", minY);
        plan.addProperty("maxYExclusive", maxY);
        plan.addProperty("columnCount", costs.columns());
        plan.addProperty("voxelCount", costs.voxels());
        plan.addProperty("estimatedQueueBytes", costs.queueBytes());
        plan.addProperty("estimatedDecodedBytes", costs.decodedBytes());
        JsonObject limits = new JsonObject();
        limits.addProperty("maxVoxels", WorldDiagnostics.MAX_CAVE_VOXELS);
        limits.addProperty("maxQueueBytes", WorldDiagnostics.MAX_CAVE_QUEUE_BYTES);
        limits.addProperty("maxDecodedBytes", WorldDiagnostics.MAX_CAVE_DECODED_BYTES);
        limits.addProperty("maxCompressedBytes", WorldDiagnostics.MAX_CAVE_COMPRESSED_BYTES);
        plan.add("limits", limits);
        return plan;
    }

    private static JsonObject bounds(int x0, int z0, int x1, int z1) {
        JsonObject result = new JsonObject();
        result.addProperty("minX", x0);
        result.addProperty("minZ", z0);
        result.addProperty("maxXExclusive", x1);
        result.addProperty("maxZExclusive", z1);
        return result;
    }
}
