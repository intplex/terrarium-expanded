package com.github.intplex.visualtest;

import com.github.intplex.earth.biome.EcoregionBiomeSource;
import com.github.intplex.earth.terrain.EarthGenerationProfile;
import com.github.intplex.earth.terrain.InlandWaterChunkPostProcessor;
import com.github.intplex.earth.terrain.SourceInputInventory;
import com.google.gson.JsonNull;
import com.google.gson.JsonObject;
import com.mojang.serialization.JsonOps;

import net.minecraft.world.level.levelgen.NoiseBasedChunkGenerator;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.util.HexFormat;

/** One primary-world observation; no control world, second endpoint or simulation modification. */
final class WaterPlacementProbe implements VerificationSession.Probe {
    private final JsonObject request;
    private final SourceInputInventory generationSources;
    private JsonObject requestedProfile, generationInventory, modelInventory;
    private WaterPlacementDiagnostics.Snapshot snapshot;

    WaterPlacementProbe(JsonObject request, SourceInputInventory sources) {
        this.request = request.deepCopy();
        generationSources = sources;
    }

    @Override
    public String id() {
        return "water-placement";
    }

    @Override
    public void beforeWorldLoad(Path run, JsonObject scenario, JsonObject preset) {
        validatePlan(request);
        require(
                generationSources != null,
                "Water-placement generation inventory was not installed before world loading");
        var resolved =
                EarthGenerationProfile.CODEC
                        .codec()
                        .parse(JsonOps.INSTANCE, ScenarioDefinition.profile(preset))
                        .getOrThrow();
        requestedProfile =
                EarthGenerationProfile.CODEC
                        .codec()
                        .encodeStart(JsonOps.INSTANCE, resolved)
                        .getOrThrow()
                        .getAsJsonObject();
    }

    static void validatePlan(JsonObject request) {
        require(
                request.has("waterPlacement") && request.get("waterPlacement").isJsonObject(),
                "Water placement requires a preflight plan");
        JsonObject plan = request.getAsJsonObject("waterPlacement"),
                bounds = request.getAsJsonObject("blockBounds");
        require(
                WorldDiagnostics.caveBounds(bounds).equals(plan.getAsJsonObject("blockBounds")),
                "Water-placement preflight interior differs");
        var costs =
                WaterPlacementDiagnostics.costs(
                        bounds, integer(plan, "minY"), integer(plan, "maxYExclusive"));
        requireLong(plan, "columnCount", costs.columns());
        requireLong(plan, "voxelCount", costs.voxels());
        requireLong(plan, "estimatedRetainedBytes", costs.estimatedRetainedBytes());
        requireLong(plan, "snapshotCount", 1);
        JsonObject limits = plan.getAsJsonObject("limits");
        requireLong(limits, "maxColumns", WaterPlacementDiagnostics.MAX_COLUMNS);
        requireLong(limits, "maxVoxels", WaterPlacementDiagnostics.MAX_VOXELS);
        requireLong(limits, "maxCompressedBytes", WaterPlacementDiagnostics.MAX_COMPRESSED_BYTES);
        requireLong(limits, "maxDecodedBytes", WaterPlacementDiagnostics.MAX_DECODED_BYTES);
        requireLong(
                limits, "maxEstimatedRetainedBytes", WaterPlacementDiagnostics.MAX_RESIDENT_BYTES);
    }

    @Override
    public void beforeCapture(VerificationSession.Context context) {
        require(
                generationSources != null && generationInventory == null,
                "Water-placement generation inventory unavailable or already frozen");
        generationSources.close();
        generationInventory = generationSources.toJson();
    }

    @Override
    public JsonObject capture(VerificationSession.Context context) throws Exception {
        require(
                snapshot == null && generationInventory != null && requestedProfile != null,
                "Water-placement snapshot lacks retained inputs or already exists");
        validatePlan(request);
        var server = context.server();
        var level = server.overworld();
        var generator = (NoiseBasedChunkGenerator) level.getChunkSource().getGenerator();
        var profile = ((EcoregionBiomeSource) generator.getBiomeSource()).generationProfile();
        JsonObject encoded =
                EarthGenerationProfile.CODEC
                        .codec()
                        .encodeStart(JsonOps.INSTANCE, profile)
                        .getOrThrow()
                        .getAsJsonObject();
        JsonObject metadata = request.getAsJsonObject("waterPlacement").deepCopy();
        metadata.remove("limits");
        metadata.addProperty("schemaVersion", 1);
        metadata.addProperty("kind", "water-placement-evidence");
        metadata.addProperty("policyVersion", WaterPlacementDiagnostics.POLICY);
        metadata.addProperty("phase", VerificationSession.PHASE);
        metadata.addProperty("tick", context.tick());
        metadata.addProperty("gameTime", context.gameTime());
        metadata.add("haloChunks", request.get("haloChunks").deepCopy());
        metadata.add("observedFootprint", context.footprint());
        metadata.addProperty(
                "sourceReferencePolicyVersion",
                TerrainInvestigationEvidence.SOURCE_REFERENCE_POLICY);
        metadata.addProperty("modelReferencePhase", WaterPlacementDiagnostics.MODEL_PHASE);
        JsonObject clock = new JsonObject();
        clock.addProperty("tick", context.tick());
        clock.addProperty("gameTime", context.gameTime());
        metadata.add("modelReferenceClock", clock);
        metadata.add("profile", encoded);
        metadata.add("requestedProfile", requestedProfile.deepCopy());
        metadata.addProperty("profileMatchesRetained", encoded.equals(requestedProfile));
        metadata.addProperty(
                "profileSha256",
                HexFormat.of()
                        .formatHex(
                                MessageDigest.getInstance("SHA-256")
                                        .digest(
                                                encoded.toString()
                                                        .getBytes(StandardCharsets.UTF_8))));
        metadata.add("generationVersion", JsonNull.INSTANCE);
        metadata.addProperty(
                "generationVersionPolicy",
                "Production has no independent generation version; compare retained code identity and resolved profile.");
        metadata.addProperty("seaLevel", profile.seaLevel());
        metadata.addProperty(
                "inlandWaterPlacementEnabled",
                InlandWaterChunkPostProcessor.shouldProcess(generator));
        metadata.addProperty("candidatePolicy", WaterPlacementDiagnostics.CANDIDATE_POLICY);
        metadata.addProperty(
                "sourceScope",
                "Generation inventory freezes before every initial probe. The model-reference inventory records only this later supporting sampling; both are conservative batches with no per-column identity.");
        metadata.addProperty(
                "intervalPolicy",
                "Complete build-height, ascending half-open intervals retain exact block state, fluid ID, source, amount, falling, waterlogging, air, ice and collision support; no absent interval means dry.");
        metadata.addProperty(
                "waterloggingPolicy",
                "Interval waterlogged reads the actual WATERLOGGED property. Aquatic plants without that property remain embedded water. Original WorldDiagnostics column scans retain their broader non-plain-water cover convention.");
        metadata.addProperty(
                "supportPolicy",
                "upperFaceFull is the actual collision shape's UP face; collisionFull is its full cube test. Bounded FULL neighbours only; unknown neighbour-dependent shapes remain null. A snapshot cannot prove generation-time support.");
        metadata.addProperty(
                "interpretation",
                "A single snapshot cannot establish cause, placement instant, fluid history or equilibrium; legitimate submerged shafts, isolated bed infill and cave water below mapped bands are descriptive observations.");
        try (SourceInputInventory sources =
                SourceInputInventory.start(WaterPlacementDiagnostics.MODEL_PHASE)) {
            snapshot = WorldDiagnostics.snapshotWaterPlacement(server, metadata, context.region());
            sources.close();
            modelInventory = sources.toJson();
        }
        return snapshot.metadata();
    }

    @Override
    public JsonObject write(Path run, JsonObject captured) throws Exception {
        require(
                snapshot != null && snapshot.metadata().equals(captured),
                "Water-placement metadata changed before encoding");
        JsonObject result = WaterPlacementDiagnostics.write(run, snapshot);
        Path directory = run.resolve("verification/water-placement");
        Path generation = directory.resolve("source-inventory.json"),
                model = directory.resolve("model-source-inventory.json");
        require(
                !Files.exists(generation) && !Files.exists(model),
                "Water-placement source inventories already exist");
        FoundationFiles.writeRecord(generation, generationInventory);
        FoundationFiles.writeRecord(model, modelInventory);
        result.add("sourceInventory", WaterPlacementDiagnostics.reference(run, generation));
        result.add("modelSourceInventory", WaterPlacementDiagnostics.reference(run, model));
        snapshot = null;
        return result;
    }

    private static int integer(JsonObject record, String key) {
        return WorldDiagnostics.caveInteger(record, key);
    }

    private static void requireLong(JsonObject record, String key, long expected) {
        require(
                record != null
                        && record.has(key)
                        && record.get(key).getAsBigDecimal().longValueExact() == expected,
                "Water-placement preflight differs: " + key);
    }

    private static void require(boolean condition, String message) {
        if (!condition) {
            throw new IllegalArgumentException(message);
        }
    }
}
