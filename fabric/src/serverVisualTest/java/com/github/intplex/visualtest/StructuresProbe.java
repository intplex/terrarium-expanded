package com.github.intplex.visualtest;

import com.github.intplex.earth.biome.EcoregionBiomeSource;
import com.github.intplex.earth.terrain.EarthGenerationProfile;
import com.github.intplex.earth.terrain.EarthWorldgenToggles;
import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import com.mojang.serialization.JsonOps;

import net.minecraft.core.registries.Registries;
import net.minecraft.resources.ResourceLocation;
import net.minecraft.world.level.levelgen.NoiseBasedChunkGenerator;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.Set;
import java.util.TreeSet;

/** Opt-in census of actual starts in completed chunks, without block or placement scans. */
final class StructuresProbe implements VerificationSession.Probe {
    private final JsonObject request;
    private final RegionBounds bounds;
    private boolean requestedStructures;
    private EarthWorldgenToggles requestedToggles;
    private JsonObject capturedMetadata, records, monumentConfiguration;

    StructuresProbe(JsonObject request, RegionBounds bounds) {
        this.request = request.deepCopy();
        this.bounds = bounds;
    }

    @Override
    public String id() {
        return "structures";
    }

    @Override
    public void beforeWorldLoad(Path run, JsonObject scenario, JsonObject preset) {
        require(
                WorldDiagnostics.caveBounds(bounds.toJson().getAsJsonObject("interior"))
                        .equals(
                                WorldDiagnostics.caveBounds(
                                        request.getAsJsonObject("blockBounds"))),
                "Structure selection differs from generated bounds");
        require(
                scenario.has("serverProperties")
                        && scenario.getAsJsonObject("serverProperties").has("generate-structures"),
                "Structure request omitted retained generate-structures setting");
        var setting = scenario.getAsJsonObject("serverProperties").get("generate-structures");
        require(
                setting.isJsonPrimitive() && setting.getAsJsonPrimitive().isBoolean(),
                "Retained generate-structures must be boolean");
        requestedStructures = setting.getAsBoolean();
        requestedToggles =
                EarthGenerationProfile.CODEC
                        .codec()
                        .parse(JsonOps.INSTANCE, ScenarioDefinition.profile(preset))
                        .getOrThrow()
                        .worldgenToggles();
        require(
                request.has("structures") && request.get("structures").isJsonObject(),
                "Structure request omitted generation switches");
        JsonObject switches = request.getAsJsonObject("structures");
        require(
                switches.equals(switches(requestedStructures, requestedToggles.villages())),
                "Structure request switches differ from retained scenario or preset");
    }

    @Override
    public JsonObject capture(VerificationSession.Context context) throws Exception {
        require(
                capturedMetadata == null && requestedToggles != null,
                "Structures already captured or missing retained settings");
        var server = context.server();
        var level = server.overworld();
        require(
                server.isSameThread()
                        && context.tick() == server.getTickCount()
                        && context.gameTime() == level.getGameTime(),
                "Structure clock differs from common observation phase");
        var generator = (NoiseBasedChunkGenerator) level.getChunkSource().getGenerator();
        var source = (EcoregionBiomeSource) generator.getBiomeSource();
        var starts = WorldDiagnostics.snapshotStructures(level, bounds);
        Set<String> ids = new TreeSet<>();
        level.registryAccess()
                .registryOrThrow(Registries.STRUCTURE)
                .keySet()
                .forEach(id -> ids.add(id.toString()));
        JsonObject generation =
                generation(
                        requestedStructures,
                        requestedToggles,
                        server.getWorldData().worldGenOptions().generateStructures(),
                        source.worldgenToggles(),
                        ids,
                        starts);
        records = StructuresDiagnostics.records(bounds, starts);
        records.addProperty("phase", VerificationSession.PHASE);
        records.addProperty("tick", context.tick());
        records.addProperty("gameTime", context.gameTime());
        records.add("generation", generation.deepCopy());
        monumentConfiguration =
                TerrainInvestigationEvidence.vanillaMonumentConfiguration(server).deepCopy();
        JsonObject metadata = new JsonObject();
        metadata.addProperty("schemaVersion", 1);
        metadata.addProperty("kind", "structures-evidence");
        metadata.addProperty("policyVersion", StructuresDiagnostics.POLICY);
        metadata.addProperty("phase", VerificationSession.PHASE);
        metadata.addProperty("tick", context.tick());
        metadata.addProperty("gameTime", context.gameTime());
        metadata.add(
                "blockBounds",
                WorldDiagnostics.caveBounds(bounds.toJson().getAsJsonObject("interior")));
        metadata.add("surveyedFootprint", StructuresDiagnostics.footprint(bounds));
        metadata.add("generation", generation);
        metadata.addProperty("uniqueStartCount", starts.size());
        capturedMetadata = metadata.deepCopy();
        return metadata;
    }

    /** Mismatches retain starts; the consumer rejects them after publication. */
    static JsonObject generation(
            boolean requestedStructures,
            EarthWorldgenToggles requestedToggles,
            boolean actualStructures,
            EarthWorldgenToggles actualToggles,
            Set<String> ids,
            List<WorldDiagnostics.Structure> starts) {
        JsonObject generation = new JsonObject();
        generation.add("requested", switches(requestedStructures, requestedToggles.villages()));
        generation.add("actual", switches(actualStructures, actualToggles.villages()));
        boolean match =
                requestedStructures == actualStructures
                        && requestedToggles.villages() == actualToggles.villages();
        JsonArray policy = new JsonArray();
        for (String id : new TreeSet<>(ids)) {
            boolean requestedAllowed = requestedToggles.allowsStructure(ResourceLocation.parse(id));
            boolean actualAllowed = actualToggles.allowsStructure(ResourceLocation.parse(id));
            JsonObject item = new JsonObject();
            item.addProperty("id", id);
            item.addProperty("requestedAllowed", requestedAllowed);
            item.addProperty("actualAllowed", actualAllowed);
            match &= requestedAllowed == actualAllowed;
            policy.add(item);
        }
        generation.add("structurePolicy", policy);
        generation.addProperty("settingsMatch", match);
        generation.addProperty("disabled", !actualStructures);
        generation.addProperty(
                "unexpectedStartCount",
                starts.stream()
                        .filter(start ->
                                !actualStructures
                                        || !actualToggles.allowsStructure(
                                                ResourceLocation.parse(start.id())))
                        .count());
        return generation;
    }

    private static JsonObject switches(boolean structures, boolean villages) {
        JsonObject switches = new JsonObject();
        switches.addProperty("generateStructures", structures);
        switches.addProperty("villages", villages);
        return switches;
    }

    @Override
    public JsonObject write(Path run, JsonObject captured) throws Exception {
        require(
                capturedMetadata != null && capturedMetadata.equals(captured),
                "Structure snapshot metadata differs before encoding");
        require(
                !Files.exists(run.resolve("data/structures.json"))
                        && !Files.exists(run.resolve("configuration/vanilla-monument.json")),
                "Structure evidence paths already exist");
        Files.createDirectories(run.resolve("data"));
        Files.createDirectories(run.resolve("configuration"));
        FoundationFiles.writeRecord(run.resolve("data/structures.json"), records);
        FoundationFiles.writeRecord(
                run.resolve("configuration/vanilla-monument.json"), monumentConfiguration);
        JsonObject written = captured.deepCopy();
        written.add("startRecords", reference(run, "data/structures.json"));
        written.add("monumentConfiguration", reference(run, "configuration/vanilla-monument.json"));
        records = null;
        monumentConfiguration = null;
        return written;
    }

    private static JsonObject reference(Path run, String path) throws Exception {
        JsonObject reference = new JsonObject();
        reference.addProperty("path", path);
        reference.addProperty("sha256", FoundationFiles.sha256(run.resolve(path)));
        reference.addProperty("bytes", Files.size(run.resolve(path)));
        return reference;
    }

    private static void require(boolean condition, String message) {
        if (!condition) {
            throw new IllegalArgumentException(message);
        }
    }
}
