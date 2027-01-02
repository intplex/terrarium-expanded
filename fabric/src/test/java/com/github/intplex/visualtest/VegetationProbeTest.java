package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.nio.file.Path;
import java.util.List;

class VegetationProbeTest {
    @TempDir Path temporary;
    private final RegionBounds bounds = new RegionBounds(-1, -1, 1, 1, 0, 10, 0, 0, "block-bounds");

    @Test
    void preflightChecksBoundsCountsLimitsAndActualSelection() {
        VegetationProbe.validatePlan(request());
        for (String key : List.of("columnCount", "voxelCount")) {
            JsonObject changed = request();
            changed.getAsJsonObject("vegetation").addProperty(key, 1);
            assertThrows(
                    IllegalArgumentException.class, () -> VegetationProbe.validatePlan(changed));
        }
        JsonObject changed = request();
        changed.getAsJsonObject("vegetation")
                .getAsJsonObject("limits")
                .addProperty("maxVoxels", Long.MAX_VALUE);
        assertThrows(IllegalArgumentException.class, () -> VegetationProbe.validatePlan(changed));
        JsonObject wrong = request();
        wrong.getAsJsonObject("vegetation").getAsJsonObject("blockBounds").addProperty("minX", 0);
        assertThrows(IllegalArgumentException.class, () -> VegetationProbe.validatePlan(wrong));
        JsonObject missing = request();
        missing.remove("vegetation");
        assertThrows(IllegalArgumentException.class, () -> VegetationProbe.validatePlan(missing));
        var different = new RegionBounds(0, 0, 1, 1, 0, 10, 0, 0, "block-bounds");
        assertThrows(
                IllegalArgumentException.class,
                () ->
                        new VegetationProbe(request(), different)
                                .beforeWorldLoad(temporary, new JsonObject(), new JsonObject()));
    }

    @Test
    void missingFullFootprintFailsBeforeWorldAccessAndNoFlagCreatesNoFiles() throws Exception {
        JsonObject request = request();
        var session =
                VerificationSession.prepare(
                        temporary,
                        request,
                        "run-vegetation",
                        "a".repeat(64),
                        bounds,
                        List.of(new VegetationProbe(request, bounds)));
        JsonObject footprint = new JsonObject();
        footprint.addProperty("complete", false);
        var context =
                new VerificationSession.Context(
                        null, temporary, bounds.toJson(), footprint, 123, 456L);
        JsonObject failed = session.capture(context);
        JsonObject outcome = failed.getAsJsonObject("probes").getAsJsonObject("vegetation");
        assertEquals("failed", outcome.get("status").getAsString());
        assertTrue(outcome.get("error").getAsString().contains("missing or non-FULL"));
        session.writeProbes(failed);
        try (var files = java.nio.file.Files.list(temporary)) {
            assertEquals(0, files.count());
        }

        request.getAsJsonArray("probes").set(0, new com.google.gson.JsonPrimitive("synthetic"));
        request.addProperty("testOnly", true);
        var noVegetation =
                VerificationSession.prepare(
                        temporary,
                        request,
                        "run-no-vegetation",
                        "a".repeat(64),
                        bounds,
                        List.of(
                                VerificationSession.synthetic(),
                                new VegetationProbe(new JsonObject(), bounds)));
        footprint.addProperty("complete", true);
        footprint.addProperty("completed_chunk_count", 4);
        footprint.addProperty("requested_chunk_count", 4);
        JsonObject observation =
                noVegetation.capture(
                        new VerificationSession.Context(
                                null, temporary, bounds.toJson(), footprint, 123, 456L));
        noVegetation.writeProbes(observation);
        assertEquals("complete", observation.get("status").getAsString());
        assertFalse(observation.getAsJsonObject("probes").has("vegetation"));
        try (var files = java.nio.file.Files.list(temporary)) {
            assertEquals(0, files.count());
        }
    }

    private JsonObject request() {
        JsonObject selected =
                WorldDiagnostics.caveBounds(bounds.toJson().getAsJsonObject("interior"));
        JsonObject plan = new JsonObject();
        plan.add("blockBounds", selected.deepCopy());
        plan.addProperty("minY", -64);
        plan.addProperty("maxYExclusive", 320);
        plan.addProperty("columnCount", 4);
        plan.addProperty("voxelCount", 1536);
        JsonObject limits = new JsonObject();
        limits.addProperty("maxColumns", VegetationDiagnostics.MAX_COLUMNS);
        limits.addProperty("maxVoxels", VegetationDiagnostics.MAX_VOXELS);
        limits.addProperty("maxCompressedBytes", VegetationDiagnostics.MAX_COMPRESSED_BYTES);
        limits.addProperty("maxDecodedBytes", VegetationDiagnostics.MAX_DECODED_BYTES);
        plan.add("limits", limits);
        JsonObject request = new JsonObject();
        request.addProperty("schemaVersion", 1);
        request.addProperty("kind", "minecraft-verification-request");
        request.addProperty("id", "vegetation-test");
        request.add("blockBounds", selected);
        request.addProperty("haloChunks", 0);
        request.add("vegetation", plan);
        JsonArray probes = new JsonArray();
        probes.add("vegetation");
        request.add("probes", probes);
        return request;
    }
}
