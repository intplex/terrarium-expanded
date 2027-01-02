package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.github.intplex.earth.terrain.EarthWorldgenToggles;
import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.Set;

class StructuresProbeTest {
    @TempDir Path temporary;
    private final RegionBounds bounds =
            new RegionBounds(-16, -16, 16, 16, 1, 10, 0, 0, "block-bounds");
    private static final EarthWorldgenToggles DEFAULT = EarthWorldgenToggles.defaults();
    private static final EarthWorldgenToggles VILLAGES =
            new EarthWorldgenToggles(false, false, false, false, false, true);

    @Test
    void validatesRequestedSwitchesAgainstTheRetainedScenarioAndPreset() {
        JsonObject scenario =
                JsonParser.parseString("{serverProperties:{'generate-structures':true}}")
                        .getAsJsonObject();
        JsonObject preset =
                JsonParser.parseString(
                                "{dimensions:{'minecraft:overworld':{generator:{biome_source:{generation:{villages:false}}}}}}")
                        .getAsJsonObject();
        new StructuresProbe(request(), bounds).beforeWorldLoad(temporary, scenario, preset);
        JsonObject changed = request();
        changed.getAsJsonObject("structures").addProperty("villages", true);
        assertThrows(
                IllegalArgumentException.class,
                () ->
                        new StructuresProbe(changed, bounds)
                                .beforeWorldLoad(temporary, scenario, preset));
        JsonObject changedSetting = scenario.deepCopy();
        changedSetting
                .getAsJsonObject("serverProperties")
                .addProperty("generate-structures", false);
        assertThrows(
                IllegalArgumentException.class,
                () ->
                        new StructuresProbe(request(), bounds)
                                .beforeWorldLoad(temporary, changedSetting, preset));
        JsonObject missing = request();
        missing.remove("structures");
        assertThrows(
                IllegalArgumentException.class,
                () ->
                        new StructuresProbe(missing, bounds)
                                .beforeWorldLoad(temporary, scenario, preset));
        JsonObject badBounds = request();
        badBounds.getAsJsonObject("blockBounds").addProperty("minX", -15);
        assertThrows(
                IllegalArgumentException.class,
                () ->
                        new StructuresProbe(badBounds, bounds)
                                .beforeWorldLoad(temporary, scenario, preset));
    }

    @Test
    void distinguishesDisabledFromEnabledZeroAndRetainsUnexpectedStarts() {
        var ids = Set.of("minecraft:monument", "minecraft:village_plains");
        var enabled = StructuresProbe.generation(true, DEFAULT, true, DEFAULT, ids, List.of());
        var disabled = StructuresProbe.generation(false, DEFAULT, false, DEFAULT, ids, List.of());
        assertFalse(enabled.get("disabled").getAsBoolean());
        assertTrue(disabled.get("disabled").getAsBoolean());
        assertTrue(disabled.get("settingsMatch").getAsBoolean());
        var start =
                new WorldDiagnostics.Structure(
                        "minecraft:monument",
                        0,
                        0,
                        new WorldDiagnostics.Box(0, 0, 0, 3, 3, 3),
                        true,
                        true);
        var unexpected =
                StructuresProbe.generation(false, DEFAULT, false, DEFAULT, ids, List.of(start));
        assertEquals(1, unexpected.get("unexpectedStartCount").getAsInt());
    }

    @Test
    void usesProductionVillagePolicyAndRecordsEveryMismatch() {
        var ids = Set.of("minecraft:monument", "minecraft:village_plains");
        var generation = StructuresProbe.generation(true, DEFAULT, true, VILLAGES, ids, List.of());
        assertFalse(generation.get("settingsMatch").getAsBoolean());
        var policies = generation.getAsJsonArray("structurePolicy");
        assertEquals(2, policies.size());
        assertTrue(policies.get(0).getAsJsonObject().get("actualAllowed").getAsBoolean());
        assertFalse(policies.get(1).getAsJsonObject().get("requestedAllowed").getAsBoolean());
        assertTrue(policies.get(1).getAsJsonObject().get("actualAllowed").getAsBoolean());
        assertFalse(
                StructuresProbe.generation(false, DEFAULT, true, DEFAULT, ids, List.of())
                        .get("settingsMatch")
                        .getAsBoolean());
    }

    @Test
    void missingFullFootprintFailsBeforeWorldAccessAndOmittedProbeWritesNothing() throws Exception {
        JsonObject request = request();
        var session =
                VerificationSession.prepare(
                        temporary,
                        request,
                        "run-structures",
                        "a".repeat(64),
                        bounds,
                        List.of(new StructuresProbe(request, bounds)));
        JsonObject footprint = new JsonObject();
        footprint.addProperty("complete", false);
        var observation =
                session.capture(
                        new VerificationSession.Context(
                                null, temporary, bounds.toJson(), footprint, 123, 456));
        var outcome = observation.getAsJsonObject("probes").getAsJsonObject("structures");
        assertEquals("failed", outcome.get("status").getAsString());
        assertTrue(outcome.get("error").getAsString().contains("missing or non-FULL"));
        session.writeProbes(observation);
        request.getAsJsonArray("probes").set(0, new com.google.gson.JsonPrimitive("synthetic"));
        request.addProperty("testOnly", true);
        var omitted =
                VerificationSession.prepare(
                        temporary,
                        request,
                        "run-omitted",
                        "a".repeat(64),
                        bounds,
                        List.of(
                                VerificationSession.synthetic(),
                                new StructuresProbe(new JsonObject(), bounds)));
        footprint.addProperty("complete", true);
        footprint.addProperty("completed_chunk_count", 16);
        footprint.addProperty("requested_chunk_count", 16);
        var result =
                omitted.capture(
                        new VerificationSession.Context(
                                null, temporary, bounds.toJson(), footprint, 123, 456));
        omitted.writeProbes(result);
        assertEquals("complete", result.get("status").getAsString());
        assertFalse(result.getAsJsonObject("probes").has("structures"));
        try (var files = Files.list(temporary)) {
            assertEquals(0, files.count());
        }
    }

    private JsonObject request() {
        JsonObject request = new JsonObject();
        request.addProperty("schemaVersion", 1);
        request.addProperty("kind", "minecraft-verification-request");
        request.addProperty("id", "structures-test");
        request.add(
                "blockBounds",
                WorldDiagnostics.caveBounds(bounds.toJson().getAsJsonObject("interior")));
        request.addProperty("haloChunks", bounds.haloChunks());
        JsonArray probes = new JsonArray();
        probes.add("structures");
        request.add("probes", probes);
        JsonObject switches = new JsonObject();
        switches.addProperty("generateStructures", true);
        switches.addProperty("villages", false);
        request.add("structures", switches);
        return request;
    }
}
