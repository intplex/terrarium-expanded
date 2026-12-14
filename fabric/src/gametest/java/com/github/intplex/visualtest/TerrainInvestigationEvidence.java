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
    static final String SOURCE_REFERENCE_POLICY = "production-source-reference-v4";
    private static final String OCEAN_MASK_POLICY = "Stored production raw ocean-mask bit; elevation-based classification, not an independent geographic shoreline or actual-block observation.";
    private static final String REPAIR_SEED_POLICY = "Ocean-only source-flood candidate: raw ocean mask, bed below seaLevel-1 and mapped sea surface within build range. Actual passable same-family fluid is an additional seed requirement; inland sources never seed this flood.";
    private static final String REPAIR_CEILING_POLICY = "oceanRepairCeilingY is the in-range ocean repair seed surface, otherwise mapped solid top. Connectivity and propagated head further constrain source flooding; this is not a universal generated-fluid ceiling.";
    private static final String MAPPED_CEILING_POLICY = "permittedWaterCeilingY retains the generic in-range mapped ocean/inland candidate surface, otherwise mapped solid top. It is supporting context for descriptive diagnostics, not proof of actual bed support, connectivity or a universal fluid ceiling.";
    private static final String INLAND_INTERIOR_POLICY = "inlandWaterInterior certifies source-water submersion eligibility: all 41 cells in a Manhattan-radius-4 neighborhood are known in-bounds inland water at the configured seasonality threshold, have no ocean-mask cells, and span at most 2 raw mapped height blocks, and the bounded component resolver has not positively classified the column as a complete small LAKE. The neighborhood is measured before terrain/lake smoothing; the complete-small-lake exclusion is applied after component resolution. Oversized/unresolved components can qualify; their RIVER fallback is not geographic river identity. No actual carved bed is observed.";
    private static final String INLAND_PLACEMENT_POLICY = "After both NOISE and AIR carvers, retain the mapped inland candidate band above an actual closed upper collision face or in a certified water interior. An eligible interior bed opening additionally fills its actual vertically connected air/passable-water shaft down to the first barrier or build minimum. Complete small LAKE components and shore/mixed open beds retain cave priority and drain ordinary water in the mapped band. Source references do not observe actual bed support, barriers, or the dynamic lower extent; inlandWaterBandMinY/MaxY remain mapped band bounds.";
    private static final String INLAND_FRONTIER_POLICY = "After CARVERS, retained inland source water in mapped bands and connected vertical shafts beside horizontal/downward AIR or other fluid families, and on owned chunk faces, is scheduled for normal fluid updates. There is no inland lateral source-producing cave flood; later normal flowing/falling water can extend beyond source bands and certified columns.";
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
            evidence.addProperty("sourceReferencePolicyVersion", SOURCE_REFERENCE_POLICY);
            evidence.addProperty("sourceSamplingPolicy", SOURCE_REFERENCE_POLICY + "; supporting inputs, never generated blocks; resampling may consume additional cached/source tiles");
            evidence.addProperty("recoveryRuleInterpretation", "Source-reference columns contain per-tile configured source zoom only, not applied recovery. Optional source provenance separately records bounded post-generation production replays; original generation decisions remain uninstrumented.");
            var generator = (NoiseBasedChunkGenerator) server.overworld().getChunkSource().getGenerator();
            var profile = ((EcoregionBiomeSource) generator.getBiomeSource()).generationProfile();
            boolean inlandWaterPlacement = InlandWaterChunkPostProcessor.shouldProcess(generator);
            int minY = server.overworld().getMinY(), maxY = minY + server.overworld().getHeight();
            var surfaceFluid = generator.generatorSettings().value().defaultFluid();
            evidence.addProperty("repairIncludesInlandWater", false);
            evidence.addProperty("inlandWaterPlacementEnabled", inlandWaterPlacement);
            evidence.addProperty("repairSurfaceFluidBlockId", BuiltInRegistries.BLOCK.getKey(surfaceFluid.getBlock()).toString());
            evidence.addProperty("repairHasSurfaceFluid", !surfaceFluid.getFluidState().isEmpty());
            evidence.addProperty("oceanMaskPolicy", OCEAN_MASK_POLICY);
            evidence.addProperty("repairSeedPolicy", REPAIR_SEED_POLICY);
            evidence.addProperty("repairCeilingPolicy", REPAIR_CEILING_POLICY);
            evidence.addProperty("mappedWaterCeilingPolicy", MAPPED_CEILING_POLICY);
            evidence.addProperty("inlandWaterPlacementPolicy", INLAND_PLACEMENT_POLICY);
            evidence.addProperty("inlandWaterInteriorPolicy", INLAND_INTERIOR_POLICY);
            evidence.addProperty("inlandFrontierPolicy", INLAND_FRONTIER_POLICY);
            evidence.addProperty("dimensionMinY", minY); evidence.addProperty("dimensionMaxYExclusive", maxY);
            evidence.add("worldgenToggles", com.github.intplex.earth.terrain.EarthWorldgenToggles.CODEC.codec().encodeStart(JsonOps.INSTANCE, profile.worldgenToggles()).getOrThrow());
            Path samples = data.resolve("source-samples.json.gz");
            try (var writer = new JsonWriter(new OutputStreamWriter(new GZIPOutputStream(Files.newOutputStream(samples)), StandardCharsets.UTF_8))) {
                writer.beginObject(); writer.name("schemaVersion").value(1);
                writer.name("policyVersion").value(SOURCE_REFERENCE_POLICY);
                writer.name("snapshotTick").value(server.getTickCount());
                writer.name("repairIncludesInlandWater").value(false);
                writer.name("inlandWaterPlacementEnabled").value(inlandWaterPlacement);
                writer.name("oceanMaskPolicy").value(OCEAN_MASK_POLICY);
                writer.name("repairSeedPolicy").value(REPAIR_SEED_POLICY);
                writer.name("repairCeilingPolicy").value(REPAIR_CEILING_POLICY);
                writer.name("mappedWaterCeilingPolicy").value(MAPPED_CEILING_POLICY);
                writer.name("inlandWaterPlacementPolicy").value(INLAND_PLACEMENT_POLICY);
                writer.name("inlandWaterInteriorPolicy").value(INLAND_INTERIOR_POLICY);
                writer.name("inlandFrontierPolicy").value(INLAND_FRONTIER_POLICY);
                writer.name("bounds"); new Gson().toJson(bounds.toJson().get("interior"), writer);
                writer.name("columns").beginArray();
                for (int z = bounds.minZ(); z < bounds.maxZExclusive(); z++) for (int x = bounds.minX(); x < bounds.maxXExclusive(); x++) {
                    int solid = TerrainService.effectiveSolidTopYAtXZ(x, z);
                    int terrain = TerrainService.terrainYAtXZ(x, z);
                    boolean ocean = TerrainService.isOceanAtXZ(x, z);
                    WaterBodyKind kind = TerrainService.inlandWaterKindAtXZ(x, z);
                    Integer inland = inlandWaterPlacement && kind != WaterBodyKind.NONE ? TerrainService.inlandWaterSurfaceYAtXZ(x, z) : null;
                    Integer surface = mappedWaterSurface(solid, profile.seaLevel(), ocean, inland);
                    Integer repairSeed = oceanRepairSeedSurface(solid, profile.seaLevel(), ocean, minY, maxY);
                    Integer inlandBandMin = inlandBandMin(solid, inland, minY, maxY);
                    var tile = EarthGenConfig.projectBlockToTerrainTile(x, z, bounds.zoom()).orElseThrow();
                    var recovery = BadTerrainTileRegistry.sourceZoomFor(bounds.zoom(), tile.tileKey());
                    writer.beginObject(); writer.name("x").value(x); writer.name("z").value(z);
                    writer.name("terrainY").value(terrain); writer.name("effectiveSolidTopY").value(solid);
                    writer.name("oceanMask").value(ocean);
                    writer.name("inlandWaterInterior").value(TerrainService.isInlandWaterInteriorAtXZ(x, z));
                    writer.name("waterBodyKind").value(kind.toString());
                    writer.name("inlandWaterY").value(inland); writer.name("mappedWaterSurfaceY").value(surface);
                    writer.name("repairSeedSurfaceY").value(repairSeed);
                    writer.name("permittedWaterCeilingY").value(permittedWaterCeiling(solid, surface, minY, maxY));
                    writer.name("oceanRepairCeilingY").value(permittedWaterCeiling(solid, repairSeed, minY, maxY));
                    writer.name("inlandWaterBandMinY").value(inlandBandMin);
                    writer.name("inlandWaterBandMaxY").value(inlandBandMin == null ? null : inland);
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

    static Integer mappedWaterSurface(int solidTopY, int seaLevel, boolean ocean, Integer inlandWaterY) {
        Integer surface = ocean && solidTopY < seaLevel - 1 ? seaLevel - 1 : null;
        if (inlandWaterY == null) return surface;
        if (surface == null) return inlandWaterY;
        return Math.max(surface, inlandWaterY);
    }

    static int permittedWaterCeiling(int solidTopY, Integer mappedSurface, int minY, int maxYExclusive) {
        return mappedSurface != null && mappedSurface >= minY && mappedSurface < maxYExclusive ? mappedSurface : solidTopY;
    }

    static Integer oceanRepairSeedSurface(int solidTopY, int seaLevel, boolean ocean, int minY, int maxYExclusive) {
        Integer surface = mappedWaterSurface(solidTopY, seaLevel, ocean, null);
        return surface != null && surface >= minY && surface < maxYExclusive ? surface : null;
    }

    static Integer inlandBandMin(int solidTopY, Integer inlandWaterY, int minY, int maxYExclusive) {
        if (inlandWaterY == null || inlandWaterY < minY || inlandWaterY >= maxYExclusive
            || solidTopY < minY || solidTopY >= maxYExclusive || solidTopY >= inlandWaterY) return null;
        return solidTopY + 1;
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
