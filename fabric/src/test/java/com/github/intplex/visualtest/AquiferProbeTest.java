package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.github.intplex.earth.terrain.SourceInputInventory;
import com.github.intplex.earth.terrain.SourceInputObservation;
import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.zip.GZIPInputStream;

class AquiferProbeTest {
    @TempDir Path temporary;

    @Test
    void fluidStatesRetainSourceFlowingAndWaterloggedAndDryIsExplicit() {
        assertEquals(
                new AquiferProbe.State(null, null, false, 0, false),
                AquiferProbe.state("minecraft:stone", "minecraft:empty", true, false, 0));
        var source = AquiferProbe.state("minecraft:water", "minecraft:water", false, true, 8);
        var flowing =
                AquiferProbe.state("minecraft:water", "minecraft:flowing_water", false, false, 3);
        var logged = AquiferProbe.state("minecraft:oak_slab", "minecraft:water", false, true, 8);
        var lava = AquiferProbe.state("minecraft:lava", "minecraft:lava", false, true, 8);
        assertTrue(source.source());
        assertFalse(source.waterlogged());
        assertFalse(flowing.source());
        assertEquals(3, flowing.amount());
        assertTrue(logged.waterlogged());
        assertFalse(lava.waterlogged());
        assertNotEquals(source, flowing);
        assertNotEquals(source, logged);
    }

    @Test
    void preflightRejectsMissingOrChangedPlansAndOversizedVolumes() {
        JsonObject request = request();
        AquiferProbe.validatePlan(request);
        JsonObject changed = request.deepCopy();
        changed.getAsJsonObject("aquifers").addProperty("voxelCount", 7);
        assertThrows(IllegalArgumentException.class, () -> AquiferProbe.validatePlan(changed));
        JsonObject wrongBounds = request.deepCopy();
        wrongBounds
                .getAsJsonObject("aquifers")
                .getAsJsonObject("blockBounds")
                .addProperty("minX", -1);
        assertThrows(IllegalArgumentException.class, () -> AquiferProbe.validatePlan(wrongBounds));
        JsonObject missing = request.deepCopy();
        missing.remove("aquifers");
        assertThrows(IllegalArgumentException.class, () -> AquiferProbe.validatePlan(missing));
        JsonObject tall = request.deepCopy();
        tall.getAsJsonObject("aquifers").addProperty("maxYExclusive", 4097);
        assertThrows(IllegalArgumentException.class, () -> AquiferProbe.validatePlan(tall));
    }

    @Test
    void generationSourceScopeClosesBeforeAnyInitialObserverAndNormalRunsDoNotInstallIt()
            throws Exception {
        assertFalse(SourceInputObservation.enabled());
        SourceInputInventory inventory = SourceInputInventory.start("minecraft-generation");
        try {
            SourceInputObservation.resource("test", "/input", new byte[] {1, 2});
            AquiferProbe probe = new AquiferProbe(request(), inventory);
            probe.beforeWorldLoad(temporary, new JsonObject(), new JsonObject());
            probe.beforeCapture(null);
            assertFalse(SourceInputObservation.enabled());
            assertEquals(1, inventory.toJson().get("recordCount").getAsInt());
            SourceInputObservation.resource("test", "/later", new byte[] {3});
            assertEquals(1, inventory.toJson().get("recordCount").getAsInt());
            assertThrows(IllegalArgumentException.class, () -> probe.beforeCapture(null));
        } finally {
            inventory.close();
        }
    }

    @Test
    void encodedSnapshotPreservesCompleteDryCoverageAndDoesNotOverwriteEvidence() throws Exception {
        JsonObject metadata = new JsonObject();
        metadata.addProperty("kind", "aquifer-fluid-evidence");
        metadata.addProperty("minY", -2);
        metadata.addProperty("maxYExclusive", 2);
        List<AquiferProbe.State> states =
                List.of(
                        AquiferProbe.state("minecraft:air", "minecraft:empty", true, false, 0),
                        AquiferProbe.state("minecraft:water", "minecraft:water", false, true, 8));
        int[] runs = {-2, -1, 0, -1, 1, 1, 1, 2, 0};
        var column = new AquiferProbe.Column(1, -1, 0, 1, true, runs);
        runs[0] = 100;
        var snapshot = new AquiferProbe.Snapshot(metadata, states, List.of(column));
        metadata.addProperty("minY", 100);
        JsonObject receipt = AquiferProbe.writeSnapshot(temporary, snapshot);
        JsonObject reference = receipt.getAsJsonObject("columns");
        Path path = temporary.resolve(reference.get("path").getAsString());
        assertEquals(FoundationFiles.sha256(path), reference.get("sha256").getAsString());
        byte[] decoded;
        try (var input = new GZIPInputStream(Files.newInputStream(path))) {
            decoded = input.readAllBytes();
        }
        assertEquals(decoded.length, reference.get("decodedBytes").getAsInt());
        JsonObject document =
                JsonParser.parseString(new String(decoded, StandardCharsets.UTF_8))
                        .getAsJsonObject();
        assertEquals("aquifer-fluid-columns-v1", document.get("kind").getAsString());
        assertEquals(-2, document.get("minY").getAsInt());
        JsonArray intervals =
                document.getAsJsonArray("columns")
                        .get(0)
                        .getAsJsonObject()
                        .getAsJsonArray("intervals");
        assertEquals(3, intervals.size());
        assertEquals(-2, intervals.get(0).getAsJsonObject().get("minY").getAsInt());
        assertTrue(intervals.get(0).getAsJsonObject().get("fluidId").isJsonNull());
        assertEquals(
                "minecraft:water", intervals.get(1).getAsJsonObject().get("fluidId").getAsString());
        assertThrows(
                IllegalArgumentException.class,
                () -> AquiferProbe.writeSnapshot(temporary, snapshot));
    }

    private static JsonObject request() {
        JsonObject bounds = new JsonObject();
        bounds.addProperty("minX", 0);
        bounds.addProperty("minZ", 0);
        bounds.addProperty("maxXExclusive", 1);
        bounds.addProperty("maxZExclusive", 1);
        JsonObject plan = new JsonObject();
        plan.add("blockBounds", bounds.deepCopy());
        plan.addProperty("minY", -2);
        plan.addProperty("maxYExclusive", 2);
        plan.addProperty("columnCount", 1);
        plan.addProperty("voxelCount", 4);
        JsonObject limits = new JsonObject();
        limits.addProperty("maxColumns", AquiferProbe.MAX_COLUMNS);
        limits.addProperty("maxVoxels", AquiferProbe.MAX_VOXELS);
        limits.addProperty("maxCompressedBytes", AquiferProbe.MAX_COMPRESSED_BYTES);
        limits.addProperty("maxDecodedBytes", AquiferProbe.MAX_DECODED_BYTES);
        plan.add("limits", limits);
        JsonObject request = new JsonObject();
        request.add("blockBounds", bounds);
        request.addProperty("haloChunks", 0);
        request.add("aquifers", plan);
        return request;
    }
}
