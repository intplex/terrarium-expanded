package com.github.intplex.visualtest;

import com.github.intplex.earth.terrain.BadTerrainTileRegistry;
import com.github.intplex.earth.terrain.EarthSamplingFacade;
import com.github.intplex.earth.terrain.TerrainSampleProvenance;
import com.github.intplex.earth.biome.EcoregionBiomeSource;
import com.github.intplex.earth.terrain.TerrainService;
import com.github.intplex.earth.terrain.InlandWaterChunkPostProcessor;
import com.github.intplex.earth.terrain.WaterBodyKind;
import com.github.intplex.earth.EarthGenConfig;
import com.google.gson.Gson;
import com.google.gson.GsonBuilder;
import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import com.google.gson.stream.JsonWriter;
import com.mojang.serialization.JsonOps;
import java.io.OutputStreamWriter;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.zip.GZIPOutputStream;
import net.minecraft.core.registries.Registries;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.resources.Identifier;
import net.minecraft.resources.RegistryOps;
import net.minecraft.resources.ResourceKey;
import net.minecraft.server.MinecraftServer;
import net.minecraft.tags.BiomeTags;
import net.minecraft.world.level.levelgen.structure.Structure;
import net.minecraft.world.level.levelgen.structure.StructureSet;
import net.minecraft.world.level.levelgen.NoiseBasedChunkGenerator;

/** Supporting inputs are deliberately separate from generated-block diagnostics. */
final class TerrainInvestigationEvidence {
    private TerrainInvestigationEvidence() { }

    static JsonObject capture(MinecraftServer server, RegionBounds bounds, Path run) {
        if (!server.isSameThread()) throw new IllegalStateException("Investigation evidence requires the server thread");
        try {
            Path data = run.resolve("data");
            Files.createDirectories(data);
            JsonObject evidence = new JsonObject();
            evidence.addProperty("schemaVersion", 1);
            evidence.addProperty("snapshotTick", server.getTickCount());
            evidence.addProperty("snapshotGameTime", server.overworld().getGameTime());
            evidence.addProperty("sourceSamplingPolicy", "production-source-reference-v1; supporting inputs, never generated blocks; resampling may consume additional cached/source tiles");
            evidence.addProperty("recoveryRuleInterpretation", "Source-reference columns contain per-tile configured source zoom only, not applied recovery. Optional source provenance separately records bounded post-generation production replays; original generation decisions remain uninstrumented.");
            var generator = (NoiseBasedChunkGenerator) server.overworld().getChunkSource().getGenerator();
            var profile = ((EcoregionBiomeSource) generator.getBiomeSource()).generationProfile();
            boolean includeInlandWater = InlandWaterChunkPostProcessor.shouldProcess(generator);
            int minY = server.overworld().getMinY(), maxY = minY + server.overworld().getHeight();
            var surfaceFluid = generator.generatorSettings().value().defaultFluid();
            evidence.addProperty("repairIncludesInlandWater", includeInlandWater);
            evidence.addProperty("repairSurfaceFluidBlockId", BuiltInRegistries.BLOCK.getKey(surfaceFluid.getBlock()).toString());
            evidence.addProperty("repairHasSurfaceFluid", !surfaceFluid.getFluidState().isEmpty());
            evidence.addProperty("repairCeilingPolicy", "EarthSurfaceWaterCavePostProcessor source-repair ceiling; mapped seed surfaces outside actual build range are ignored. Not a universal aquifer/generated-fluid ceiling; connectivity and propagated water head are additional constraints.");
            evidence.addProperty("dimensionMinY", minY); evidence.addProperty("dimensionMaxYExclusive", maxY);
            evidence.add("worldgenToggles", com.github.intplex.earth.terrain.EarthWorldgenToggles.CODEC.codec().encodeStart(JsonOps.INSTANCE, profile.worldgenToggles()).getOrThrow());
            Path samples = data.resolve("source-samples.json.gz");
            try (var writer = new JsonWriter(new OutputStreamWriter(new GZIPOutputStream(Files.newOutputStream(samples)), StandardCharsets.UTF_8))) {
                writer.beginObject(); writer.name("schemaVersion").value(1);
                writer.name("policyVersion").value("production-source-reference-v1");
                writer.name("snapshotTick").value(server.getTickCount());
                writer.name("bounds"); new Gson().toJson(bounds.toJson().get("interior"), writer);
                writer.name("columns").beginArray();
                for (int z = bounds.minZ(); z < bounds.maxZExclusive(); z++) for (int x = bounds.minX(); x < bounds.maxXExclusive(); x++) {
                    int solid = TerrainService.effectiveSolidTopYAtXZ(x, z);
                    int terrain = TerrainService.terrainYAtXZ(x, z);
                    WaterBodyKind kind = TerrainService.inlandWaterKindAtXZ(x, z);
                    Integer inland = includeInlandWater && kind != WaterBodyKind.NONE ? TerrainService.inlandWaterSurfaceYAtXZ(x, z) : null;
                    Integer surface = mappedWaterSurface(solid, profile.seaLevel(), inland);
                    Integer repairSeed = surface != null && surface >= minY && surface < maxY ? surface : null;
                    var tile = EarthGenConfig.projectBlockToTerrainTile(x, z, bounds.zoom()).orElseThrow();
                    var recovery = BadTerrainTileRegistry.sourceZoomFor(bounds.zoom(), tile.tileKey());
                    writer.beginObject(); writer.name("x").value(x); writer.name("z").value(z);
                    writer.name("terrainY").value(terrain); writer.name("effectiveSolidTopY").value(solid);
                    writer.name("waterBodyKind").value(kind.toString());
                    writer.name("inlandWaterY").value(inland); writer.name("mappedWaterSurfaceY").value(surface);
                    writer.name("repairSeedSurfaceY").value(repairSeed);
                    writer.name("permittedWaterCeilingY").value(permittedWaterCeiling(solid, surface, minY, maxY));
                    writer.name("terrainTileX").value(tile.tileKey().x()); writer.name("terrainTileZ").value(tile.tileKey().y());
                    writer.name("terrainTargetZoom").value(bounds.zoom());
                    writer.name("recoveryRuleSourceZoom").value(recovery.isPresent() ? recovery.getAsInt() : null);
                    writer.endObject();
                }
                writer.endArray(); writer.endObject();
            }
            evidence.addProperty("sourceSamples", "data/source-samples.json.gz");
            evidence.addProperty("sourceSamplesSha256", FoundationFiles.sha256(samples));
            if (TerrainSampleProvenance.enabled()) {
                Path provenance = captureProvenance(server, bounds, data);
                evidence.addProperty("sourceProvenance", "data/source-provenance.json.gz");
                evidence.addProperty("sourceProvenanceSha256", FoundationFiles.sha256(provenance));
                evidence.addProperty("sourceProvenancePhase", TerrainSampleProvenance.PHASE);
            }
            JsonObject vanilla = vanillaMonumentConfiguration(server);
            Path config = run.resolve("configuration/vanilla-monument.json");
            FoundationFiles.writeRecord(config, vanilla);
            evidence.addProperty("vanillaMonumentConfiguration", "configuration/vanilla-monument.json");
            evidence.addProperty("vanillaMonumentConfigurationSha256", FoundationFiles.sha256(config));
            FoundationFiles.writeRecord(data.resolve("investigation-inputs.json"), evidence);
            return evidence;
        } catch (Exception failure) {
            throw new IllegalStateException("Cannot archive terrain investigation inputs", failure);
        }
    }

    private static Path captureProvenance(MinecraftServer server, RegionBounds bounds, Path data) throws Exception {
        Path output = data.resolve("source-provenance.json.gz");
        Gson json = new GsonBuilder().serializeNulls().create();
        var caches = EarthSamplingFacade.LocalTileCaches.hotPathCaches(16);
        int width = bounds.maxXExclusive() - bounds.minX();
        int depth = bounds.maxZExclusive() - bounds.minZ();
        int xSamples = Math.min(64, width), zSamples = Math.min(64, depth);
        int completed = 0, failed = 0;
        try (var writer = new JsonWriter(new OutputStreamWriter(new GZIPOutputStream(Files.newOutputStream(output)), StandardCharsets.UTF_8))) {
            writer.beginObject();
            writer.name("schemaVersion").value(1);
            writer.name("phase").value(TerrainSampleProvenance.PHASE);
            writer.name("snapshotTick").value(server.getTickCount());
            writer.name("snapshotGameTime").value(server.overworld().getGameTime());
            writer.name("bounds"); json.toJson(bounds.toJson().get("interior"), writer);
            writer.name("sampling").beginObject();
            writer.name("maxSamples").value(4096);
            writer.name("maxSamplesPerAxis").value(64);
            writer.name("sampleCount").value(xSamples * zSamples);
            writer.name("selection").value("Evenly spaced integer columns on each scored axis, including both edges. Unselected columns are unobserved, never inferred.");
            writer.endObject();
            writer.name("blockEvidencePath").value("data/columns.json.gz");
            writer.name("identityPolicy").value("pngSha256 hashes the bytes decoded into the exact sampled tile object, not a candidate cache inventory. Null means no hash was recorded; source URL is not instrumented.");
            writer.name("sourceValuePolicy").value("rawMeters is the decoded primary-source value at primarySource.pixelX/pixelY before recovery. Production seam correction can change that pixel from projectedPixelX/projectedPixelY; seamPixelPatched records this explicitly.");
            writer.name("limitations").beginArray();
            writer.value("This is a new production-sampler replay after generation. It is not a trace of original chunk-generation consumption or original recovery decisions.");
            writer.value("Replay may request additional source tiles and update sampling diagnostics. Its fresh local recovery memo is separate from generation; immutable source bytes must be retained for later comparisons.");
            writer.value("Raw elevation zero is a numeric source value, not an independently verified ocean or no-data classification. Final generated blocks and their snapshot tick remain in blockEvidencePath.");
            writer.endArray();
            writer.name("columns").beginArray();
            for (int zi = 0; zi < zSamples; zi++) {
                int z = bounds.minZ() + sampleOffset(zi, zSamples, depth);
                for (int xi = 0; xi < xSamples; xi++) {
                    int x = bounds.minX() + sampleOffset(xi, xSamples, width);
                    JsonObject column;
                    try {
                        TerrainSampleProvenance replay = EarthSamplingFacade.replayTerrainSample(x, z, caches);
                        column = json.toJsonTree(replay).getAsJsonObject();
                        int reference = TerrainService.terrainYAtXZ(x, z);
                        column.addProperty("sourceReferenceTerrainY", reference);
                        column.addProperty("sourceReferenceEffectiveSolidTopY", TerrainService.effectiveSolidTopYAtXZ(x, z));
                        column.addProperty("matchesSourceReferenceTerrainY", replay.terrainY() != null && replay.terrainY() == reference);
                        column.addProperty("status", "passed");
                        completed++;
                    } catch (RuntimeException unavailable) {
                        column = new JsonObject();
                        column.addProperty("x", x); column.addProperty("z", z);
                        column.addProperty("phase", TerrainSampleProvenance.PHASE);
                        column.addProperty("status", "failed");
                        column.addProperty("reasonCode", "source-provenance-replay-failed");
                        column.addProperty("explanation", unavailable.getClass().getSimpleName() + ": " + unavailable.getMessage());
                        failed++;
                    }
                    json.toJson(column, writer);
                }
            }
            writer.endArray();
            writer.name("completedSamples").value(completed);
            writer.name("failedSamples").value(failed);
            writer.name("status").value(failed == 0 ? "passed" : completed == 0 ? "failed" : "partial");
            writer.endObject();
        }
        return output;
    }

    static int sampleOffset(int index, int samples, int length) {
        return samples <= 1 ? 0 : (int) ((long) index * (length - 1) / (samples - 1));
    }

    static Integer mappedWaterSurface(int solidTopY, int seaLevel, Integer inlandWaterY) {
        Integer surface = solidTopY < seaLevel - 1 ? seaLevel - 1 : null;
        if (inlandWaterY == null) return surface;
        if (surface == null) return inlandWaterY;
        return Math.max(surface, inlandWaterY);
    }

    static int permittedWaterCeiling(int solidTopY, Integer mappedSurface, int minY, int maxYExclusive) {
        return mappedSurface != null && mappedSurface >= minY && mappedSurface < maxYExclusive ? mappedSurface : solidTopY;
    }

    private static JsonObject vanillaMonumentConfiguration(MinecraftServer server) throws Exception {
        var ops = RegistryOps.create(JsonOps.INSTANCE, server.registryAccess());
        var structure = server.registryAccess().lookupOrThrow(Registries.STRUCTURE)
            .getOrThrow(ResourceKey.create(Registries.STRUCTURE, Identifier.withDefaultNamespace("monument"))).value();
        var set = server.registryAccess().lookupOrThrow(Registries.STRUCTURE_SET)
            .getOrThrow(ResourceKey.create(Registries.STRUCTURE_SET, Identifier.withDefaultNamespace("ocean_monuments"))).value();
        JsonObject record = new JsonObject(); record.addProperty("schemaVersion", 1);
        record.addProperty("snapshotTick", server.getTickCount());
        record.add("structure", Structure.DIRECT_CODEC.encodeStart(ops, structure).getOrThrow());
        record.add("structureSet", StructureSet.DIRECT_CODEC.encodeStart(ops, set).getOrThrow());
        JsonArray tags = new JsonArray();
        server.registryAccess().lookupOrThrow(Registries.BIOME).getOrThrow(BiomeTags.HAS_OCEAN_MONUMENT)
            .stream().map(h -> h.unwrapKey().orElseThrow().identifier().toString()).sorted().forEach(tags::add);
        record.add("resolvedMonumentBiomes", tags);
        JsonArray ocean = new JsonArray();
        server.registryAccess().lookupOrThrow(Registries.BIOME).getOrThrow(BiomeTags.IS_OCEAN)
            .stream().map(h -> h.unwrapKey().orElseThrow().identifier().toString()).sorted().forEach(ocean::add);
        record.add("resolvedOceanBiomes", ocean);
        JsonArray resources = new JsonArray();
        for (String path : new String[] {"worldgen/structure_set/ocean_monuments.json", "worldgen/structure/monument.json", "tags/worldgen/biome/has_structure/ocean_monument.json", "tags/worldgen/biome/is_ocean.json"}) {
            Identifier id = Identifier.withDefaultNamespace(path);
            for (var resource : server.getResourceManager().getResourceStack(id)) {
                JsonObject item = new JsonObject(); item.addProperty("resource", id.toString()); item.addProperty("packId", resource.sourcePackId());
                try (var reader = resource.openAsReader()) { item.add("json", JsonParser.parseReader(reader)); }
                resources.add(item);
            }
        }
        record.add("resourceStack", resources);
        record.addProperty("eligibilityLimit", "Surface biome-tag coverage is descriptive; radius and height eligibility remain the actual vanilla monument predicate, not an area-derived expected count.");
        return record;
    }
}
