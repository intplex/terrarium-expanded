package com.github.intplex.visualtest;

import com.github.intplex.earth.EarthGenConfig;
import com.github.intplex.earth.biome.EcoregionBiomeSource;
import com.github.intplex.earth.terrain.BadTerrainTileRegistry;
import com.github.intplex.earth.terrain.EarthSamplingFacade;
import com.github.intplex.earth.terrain.InlandWaterChunkPostProcessor;
import com.github.intplex.earth.terrain.MappedWaterPolicy;
import com.github.intplex.earth.terrain.SourceInputInventory;
import com.github.intplex.earth.terrain.TerrainChunkView;
import com.github.intplex.earth.terrain.TerrainSampleProvenance;
import com.github.intplex.earth.terrain.TerrainService;
import com.github.intplex.earth.terrain.WaterBodyKind;
import com.google.gson.Gson;
import com.google.gson.GsonBuilder;
import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import com.google.gson.stream.JsonWriter;
import com.mojang.serialization.JsonOps;

import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.core.registries.Registries;
import net.minecraft.resources.RegistryOps;
import net.minecraft.resources.ResourceKey;
import net.minecraft.resources.ResourceLocation;
import net.minecraft.server.MinecraftServer;
import net.minecraft.tags.BiomeTags;
import net.minecraft.world.level.levelgen.NoiseBasedChunkGenerator;
import net.minecraft.world.level.levelgen.structure.Structure;
import net.minecraft.world.level.levelgen.structure.StructureSet;

import java.io.OutputStreamWriter;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.zip.GZIPOutputStream;

/** Supporting inputs are deliberately separate from generated-block diagnostics. */
final class TerrainInvestigationEvidence {
    static final String SOURCE_REFERENCE_POLICY = "production-source-reference-v11";
    private static final String OCEAN_MASK_POLICY =
            "Stored accepted production ocean classification. With terrain_fixes=none it is the raw elevation-based mask. The default isolated_columns mode may raise an isolated deep ocean inversion supported by known mapped water to the lowest of eight non-ocean neighbors at or above sea level. The drop must exceed four blocks and middle-six neighbor relief must be at most two. Equality with sea level additionally requires at least four neighbors strictly above sea level and an observed 5-by-5 raw-mask neighborhood with no other ocean cell. It is not an independent geographic shoreline or an actual-block observation; original source rasters/replays remain separate.";
    private static final String SOURCE_REFINEMENT_POLICY =
            "Source correction flags remain independent and enabled by default; explicit OFF values remain supported. isolated_columns reads immutable post-legacy-cleanup DEM neighborhoods. Strict unit peaks retain water-adjacent shelves. A mixed-height high island may cap at its observed perimeter maximum only with complete eight-connected closure, at most eight members/span five, a general peak at least four blocks above the cap, at least three quarters of perimeter cells within two blocks below it, and consistent complete five-by-five member medians. Members only one block above the cap remain unchanged. The separate lowWetTerrainPolicy describes the additional known-water exception for smaller peaks. A separate tall singleton can use six of eight peers within two blocks below their maximum when all peers are non-ocean; its rise must be at least four. Existing robust peaks and known-water ocean inversion rules remain. Metric sampling includes the complete component, member-median and legacy-neighbor dependencies. Single-pixel and plateau water corrections retain their existing beds exactly; they never excavate or restore terrain to fit water. Suppression removes a candidate when its lower head intersects its bed; initial pixel infill requires existing room. Known source-water observations require recognized nonzero-alpha pixels, not merely a loaded tile. Complete LAKE levels remain preserved/inherited only when consistent. Terrain and beds also include the older lake-depth/median policies; the water-correction bed guarantee is relative to those inputs. Actual placement still requires a physical closed bed or the declared raw-water submersion support.";
    private static final String WATER_HEAD_TOPOLOGY_POLICY =
            "After terrain correction and initial pixel rules, a raw known wet RIVER center whose current head still equals its accepted terrain head may receive a bounded source-head plateau correction. Four-connected equal-head plateaus must be complete, span at most five blocks per axis, and have available in-bounds accepted non-ocean observations. Suppression accepts at most eight cells: all outside wet contacts must be exactly one block lower, and a contact must reach at least max(8,2*plateauCells) connected known raw-wet cells at that lower head within Manhattan radius three. It retains the previous bed exactly. A bed below the target head permits lower water; a bed at or above that head becomes a NONE water candidate with the same bed, exposing a shore shelf without digging it. Infill accepts at most four cells: all outside wet contacts must be exactly one block higher and one contact must reach at least sixteen connected known raw-wet cells at that head within radius three. It raises the head one block while retaining the bed. Every dry boundary must have modeled terrain at or above the resulting water head; such a bank can have an unknown GSW pixel without inferring unknown water. Unknown wet cells, missing boundaries, ocean, other wet heads, complete LAKE decisions and inferred raw-dry centers are excluded. All decisions read immutable accepted heights/ocean and original raw-water masks, never earlier water decisions. This certifies mapped source-head support, not final physical fluid connectivity. The original 41-cell interior certificate is unchanged; NONE has no artificial inland fill band even if that raw bit is true. Physical cave priority, ocean submersion and later normal flow remain separate.";
    private static final String REPAIR_SEED_POLICY =
            "Ocean-only source-flood candidate: accepted production ocean mask, bed below seaLevel-1 and mapped sea surface within build range. Actual passable same-family fluid is an additional seed requirement; inland sources never seed this flood. Optional isolated-column terrain correction can remove a raw isolated ocean inversion from this accepted mask.";
    private static final String REPAIR_CEILING_POLICY =
            "oceanRepairCeilingY is the in-range ocean repair seed surface, otherwise mapped solid top. Connectivity and propagated head further constrain source flooding; this is not a universal generated-fluid ceiling.";
    private static final String MAPPED_CEILING_POLICY =
            "permittedWaterCeilingY retains the generic in-range mapped ocean/inland candidate surface, otherwise mapped solid top. It is supporting context for descriptive diagnostics, not proof of actual bed support, connectivity or a universal fluid ceiling.";
    private static final String INLAND_INTERIOR_POLICY =
            "inlandWaterInterior certifies source-water submersion eligibility, not actual carved support. Oversized/unresolved fallback RIVER columns keep the original raw 41-cell Manhattan-radius-4 certificate: known in-bounds inland water, no ocean, at most two raw mapped height blocks of spread before smoothing. A positively complete LAKE instead requires water_infill and the stronger completeLakeSubmersionPolicy. RIVER is not geographic river identity. NONE candidates have no artificial inland band.";
    private static final String COMPLETE_LAKE_SUBMERSION_POLICY =
            "With water_infill enabled, a complete bounded LAKE can submerge only its width-connected flat-water interior. Traversal cells require every raw known wet/non-ocean cell in a radius-four diamond to have exactly the resolved lake head. That four-connected interior lobe must contain a radius-eight diamond (145 cells) with the same strict raw-water/head observations. Unsupported narrow lobes and shore cells keep cave priority. The certificate reads only the already complete raw lake component, before terrain/lake smoothing; it makes no extra source queries, changes no mapped bed or level, and does not prove three-dimensional cave containment. Shared immutable membership remains tied to the whole cached lake decision. New complete-lake cave infill runs at LIGHT entry only for real newly generated ProtoChunks still at INITIALIZE_LIGHT, after the three-by-three feature-write neighborhood has finished decoration and before lightChunk. Loaded FULL/Imposter chunks and earlier or later phases are excluded before sampling. NOISE and CARVERS retain the earlier complete-lake bed policy so the new infill cannot influence terrain/feature material selection.";
    private static final String INLAND_PLACEMENT_POLICY =
            "At NOISE and CARVERS, retain mapped inland bands above an actual closed upper collision face or in the existing unresolved RIVER water interior; complete LAKE breaches keep their earlier cave-first policy through feature generation. Before lighting, eligible complete-lake interiors may retain their band and fill actual vertically connected air/passable-water shafts down to the first barrier or build minimum. The late pass filters out RIVER, ocean and unsupported lake columns, writes no solid blocks, and leaves mapped levels and beds unchanged. Source references do not observe actual barriers or dynamic lower extents; inlandWaterBandMinY/MaxY remain mapped band bounds.";
    private static final String INLAND_FRONTIER_POLICY =
            "After CARVERS, existing retained inland sources receive normal fluid updates beside horizontal/downward AIR, other fluid families and owned chunk faces. The new complete-lake infill schedules its retained band and connected shaft fronts again before lighting. There is no inland lateral source-producing flood; later ordinary flow, falling blocks and lava/water contact are separate Minecraft updates and may extend beyond source bands/certified columns.";
    private static final String INLAND_BED_INFILL_POLICY =
            "With water_infill enabled, a separate CARVERS-only pass may restore one missing mapped-bed voxel as source water when its immediately lower block is a fluid-free full collision cube and the raw known wet center has two opposed raw known wet non-ocean peers at the same mapped head. It does not restore the drained mapped band or any lower shaft, replace plants/other fluids, or seed inferred raw-dry centers. Its candidate voxel is effectiveSolidTopY, below inlandWaterBandMinY; source references do not establish actual floor/support eligibility. New bed water receives normal fluid updates; later vanilla source formation and flow decide whether upper water returns.";
    private static final String LOW_WET_TERRAIN_POLICY =
            "The bounded terrain-component rule also accepts a peak rise of two or three only with a positively known-wet member that is itself at least two above the cap, identical complete member medians at the cap or one below, and sixteen four-connected known-wet non-ocean cells at that ambient level reached from a direct component contact. Support lies in the intersection of every member's existing radius-six source window. Existing closure, size, perimeter and one-block shoulder guards remain. Dry small knolls cannot borrow this exception from a wet protected shoulder; missing and unknown source observations never add support.";
    private static final String PERCHED_WATER_POLICY =
            "Additional water_suppression removes a complete four-connected patch of at most eight raw known-wet RIVER sources spanning at most five blocks per axis above an observed lower water body. Every upper member's immutable initial mapped bed must be at or above the lower head and below its own head. The patch needs two distinct known lower wet contacts and sixteen connected known-wet donors exactly at the chosen lower head, seeded at a direct contact inside the common member radius-six source window. Known lower wet or seasonal/dry outlets are drainage, never donors. Unknown dry boundaries qualify only as modeled solid bank at or above the lower head; unknown low banks, unknown wet cells, unavailable observations and ocean reject the plan. Highest supported lower heads are tried first. Complete LAKE decisions, inferred water and altered original bands are excluded. Only the water candidate becomes NONE; every mapped bed remains unchanged. Decisions read immutable source heights, masks and initial water-analysis beds.";

    private TerrainInvestigationEvidence() {}

    /** The same full-resolution production reference used by the cave-volume observer. */
    record MappedColumn(
            int terrainY,
            int effectiveSolidTopY,
            boolean oceanMask,
            boolean inlandWaterInterior,
            String waterBodyKind,
            Integer inlandWaterY,
            Integer mappedWaterSurfaceY,
            int permittedWaterCeilingY,
            boolean waterDataComplete) {}

    static MappedColumn mappedColumn(
            TerrainChunkView view,
            int x,
            int z,
            boolean inlandPlacement,
            int seaLevel,
            int minY,
            int maxY) {
        if (!view.inBounds(x, z)) {
            throw new IllegalArgumentException(
                    "Mapped cave column outside Earth coverage: " + x + "," + z);
        }
        int solid = view.effectiveSolidTopY(x, z);
        boolean ocean = view.oceanAt(x, z);
        WaterBodyKind kind = view.waterBodyKind(x, z);
        int candidate =
                inlandPlacement
                        ? view.mappedInlandWaterY(x, z)
                        : MappedWaterPolicy.NO_SURFACE_WATER;
        Integer inland = candidate == MappedWaterPolicy.NO_SURFACE_WATER ? null : candidate;
        Integer surface = mappedWaterSurface(solid, seaLevel, ocean, inland);
        return new MappedColumn(
                view.terrainY(x, z),
                solid,
                ocean,
                view.inlandWaterInteriorAt(x, z),
                kind.toString(),
                inland,
                surface,
                permittedWaterCeiling(solid, surface, minY, maxY),
                view.waterDataComplete());
    }

    static JsonObject capture(MinecraftServer server, RegionBounds bounds, Path run) {
        if (!server.isSameThread()) {
            throw new IllegalStateException("Investigation evidence requires the server thread");
        }
        try {
            Path data = run.resolve("data");
            Files.createDirectories(data);
            JsonObject evidence = new JsonObject();
            evidence.addProperty("schemaVersion", 1);
            evidence.addProperty("snapshotTick", server.getTickCount());
            evidence.addProperty("snapshotGameTime", server.overworld().getGameTime());
            evidence.addProperty("dimension", server.overworld().dimension().location().toString());
            evidence.add("productionIdentity", SharedProductionIdentity.capture());
            evidence.add("modelResources", modelResources(server));
            JsonObject generationIdentity = DiagnosticSourceInventory.finishGeneration(run);
            if (generationIdentity != null) {
                evidence.add("generationSourceInventory", generationIdentity);
            }
            evidence.addProperty("sourceReferencePolicyVersion", SOURCE_REFERENCE_POLICY);
            evidence.addProperty(
                    "sourceSamplingPolicy",
                    SOURCE_REFERENCE_POLICY
                            + "; supporting inputs, never generated blocks; resampling may consume additional cached/source tiles");
            evidence.addProperty(
                    "recoveryRuleInterpretation",
                    "Source-reference columns contain per-tile configured source zoom only, not applied recovery. Optional source provenance separately records bounded post-generation production replays; original generation decisions remain uninstrumented.");
            var generator =
                    (NoiseBasedChunkGenerator) server.overworld().getChunkSource().getGenerator();
            var profile = ((EcoregionBiomeSource) generator.getBiomeSource()).generationProfile();
            boolean inlandWaterPlacement = InlandWaterChunkPostProcessor.shouldProcess(generator);
            int minY = server.overworld().getMinBuildHeight(),
                    maxY = minY + server.overworld().getHeight();
            var surfaceFluid = generator.generatorSettings().value().defaultFluid();
            evidence.addProperty("repairIncludesInlandWater", false);
            evidence.addProperty("inlandWaterPlacementEnabled", inlandWaterPlacement);
            evidence.addProperty("terrainFixesMode", profile.terrainFixes());
            evidence.addProperty(
                    "waterSuppressionEnabled",
                    inlandWaterPlacement && profile.inlandWater().waterSuppression());
            evidence.addProperty(
                    "waterInfillEnabled",
                    inlandWaterPlacement && profile.inlandWater().waterInfill());
            evidence.addProperty("sourceRefinementPolicy", SOURCE_REFINEMENT_POLICY);
            evidence.addProperty("waterHeadTopologyPolicy", WATER_HEAD_TOPOLOGY_POLICY);
            evidence.addProperty("lowWetTerrainPolicy", LOW_WET_TERRAIN_POLICY);
            evidence.addProperty("perchedWaterSuppressionPolicy", PERCHED_WATER_POLICY);
            evidence.addProperty("inlandBedInfillPolicy", INLAND_BED_INFILL_POLICY);
            evidence.addProperty(
                    "repairSurfaceFluidBlockId",
                    BuiltInRegistries.BLOCK.getKey(surfaceFluid.getBlock()).toString());
            evidence.addProperty("repairHasSurfaceFluid", !surfaceFluid.getFluidState().isEmpty());
            evidence.addProperty("oceanMaskPolicy", OCEAN_MASK_POLICY);
            evidence.addProperty("repairSeedPolicy", REPAIR_SEED_POLICY);
            evidence.addProperty("repairCeilingPolicy", REPAIR_CEILING_POLICY);
            evidence.addProperty("mappedWaterCeilingPolicy", MAPPED_CEILING_POLICY);
            evidence.addProperty("inlandWaterPlacementPolicy", INLAND_PLACEMENT_POLICY);
            evidence.addProperty("inlandWaterInteriorPolicy", INLAND_INTERIOR_POLICY);
            evidence.addProperty("completeLakeSubmersionPolicy", COMPLETE_LAKE_SUBMERSION_POLICY);
            evidence.addProperty("inlandFrontierPolicy", INLAND_FRONTIER_POLICY);
            evidence.addProperty("dimensionMinY", minY);
            evidence.addProperty("dimensionMaxYExclusive", maxY);
            evidence.add(
                    "worldgenToggles",
                    com.github.intplex.earth.terrain.EarthWorldgenToggles.CODEC
                            .codec()
                            .encodeStart(JsonOps.INSTANCE, profile.worldgenToggles())
                            .getOrThrow());
            Path samples = data.resolve("source-samples.json.gz");
            JsonObject modelIdentity;
            try (SourceInputInventory sources =
                    SourceInputInventory.start("diagnostic-source-reference")) {
                try (var writer =
                        new JsonWriter(
                                new OutputStreamWriter(
                                        new GZIPOutputStream(Files.newOutputStream(samples)),
                                        StandardCharsets.UTF_8))) {
                    writer.beginObject();
                    writer.name("schemaVersion").value(1);
                    writer.name("policyVersion").value(SOURCE_REFERENCE_POLICY);
                    writer.name("snapshotTick").value(server.getTickCount());
                    writer.name("repairIncludesInlandWater").value(false);
                    writer.name("inlandWaterPlacementEnabled").value(inlandWaterPlacement);
                    writer.name("terrainFixesMode").value(profile.terrainFixes());
                    writer.name("waterSuppressionEnabled")
                            .value(
                                    inlandWaterPlacement
                                            && profile.inlandWater().waterSuppression());
                    writer.name("waterInfillEnabled")
                            .value(inlandWaterPlacement && profile.inlandWater().waterInfill());
                    writer.name("sourceRefinementPolicy").value(SOURCE_REFINEMENT_POLICY);
                    writer.name("waterHeadTopologyPolicy").value(WATER_HEAD_TOPOLOGY_POLICY);
                    writer.name("lowWetTerrainPolicy").value(LOW_WET_TERRAIN_POLICY);
                    writer.name("perchedWaterSuppressionPolicy").value(PERCHED_WATER_POLICY);
                    writer.name("inlandBedInfillPolicy").value(INLAND_BED_INFILL_POLICY);
                    writer.name("oceanMaskPolicy").value(OCEAN_MASK_POLICY);
                    writer.name("repairSeedPolicy").value(REPAIR_SEED_POLICY);
                    writer.name("repairCeilingPolicy").value(REPAIR_CEILING_POLICY);
                    writer.name("mappedWaterCeilingPolicy").value(MAPPED_CEILING_POLICY);
                    writer.name("inlandWaterPlacementPolicy").value(INLAND_PLACEMENT_POLICY);
                    writer.name("inlandWaterInteriorPolicy").value(INLAND_INTERIOR_POLICY);
                    writer.name("completeLakeSubmersionPolicy")
                            .value(COMPLETE_LAKE_SUBMERSION_POLICY);
                    writer.name("inlandFrontierPolicy").value(INLAND_FRONTIER_POLICY);
                    writer.name("bounds");
                    new Gson().toJson(bounds.toJson().get("interior"), writer);
                    writer.name("columns").beginArray();
                    for (int z = bounds.minZ(); z < bounds.maxZExclusive(); z++) {
                        for (int x = bounds.minX(); x < bounds.maxXExclusive(); x++) {
                            MappedColumn mapped =
                                    mappedColumn(
                                            TerrainService.chunkViewAt(x, z),
                                            x,
                                            z,
                                            inlandWaterPlacement,
                                            profile.seaLevel(),
                                            minY,
                                            maxY);
                            int solid = mapped.effectiveSolidTopY(), terrain = mapped.terrainY();
                            boolean ocean = mapped.oceanMask();
                            Integer inland = mapped.inlandWaterY(),
                                    surface = mapped.mappedWaterSurfaceY();
                            Integer repairSeed =
                                    oceanRepairSeedSurface(
                                            solid, profile.seaLevel(), ocean, minY, maxY);
                            Integer inlandBandMin = inlandBandMin(solid, inland, minY, maxY);
                            var tile =
                                    EarthGenConfig.projectBlockToTerrainTile(x, z, bounds.zoom())
                                            .orElseThrow();
                            var recovery =
                                    BadTerrainTileRegistry.sourceZoomFor(
                                            bounds.zoom(), tile.tileKey());
                            writer.beginObject();
                            writer.name("x").value(x);
                            writer.name("z").value(z);
                            writer.name("terrainY").value(terrain);
                            writer.name("effectiveSolidTopY").value(solid);
                            writer.name("oceanMask").value(ocean);
                            writer.name("inlandWaterInterior").value(mapped.inlandWaterInterior());
                            writer.name("waterBodyKind").value(mapped.waterBodyKind());
                            writer.name("waterDataComplete").value(mapped.waterDataComplete());
                            writer.name("inlandWaterY").value(inland);
                            writer.name("mappedWaterSurfaceY").value(surface);
                            writer.name("repairSeedSurfaceY").value(repairSeed);
                            writer.name("permittedWaterCeilingY")
                                    .value(permittedWaterCeiling(solid, surface, minY, maxY));
                            writer.name("oceanRepairCeilingY")
                                    .value(permittedWaterCeiling(solid, repairSeed, minY, maxY));
                            writer.name("inlandWaterBandMinY").value(inlandBandMin);
                            writer.name("inlandWaterBandMaxY")
                                    .value(inlandBandMin == null ? null : inland);
                            writer.name("terrainTileX").value(tile.tileKey().x());
                            writer.name("terrainTileZ").value(tile.tileKey().y());
                            writer.name("terrainTargetZoom").value(bounds.zoom());
                            writer.name("recoveryRuleSourceZoom")
                                    .value(recovery.isPresent() ? recovery.getAsInt() : null);
                            writer.endObject();
                        }
                    }
                    writer.endArray();
                    writer.endObject();
                }
                sources.close();
                modelIdentity = sources.toJson();
            }
            Path modelInventory = data.resolve("model-source-inventory.json");
            FoundationFiles.writeRecord(modelInventory, modelIdentity);
            evidence.add(
                    "modelSourceInventory",
                    DiagnosticSourceInventory.reference(run, modelInventory));
            evidence.addProperty(
                    "modelSourceInventoryScope",
                    "Only the post-generation source-reference sampling, excluding optional provenance replay. Cached snapshots may make its consumed-byte inventory incomplete; the separate generation inventory is context and never fills that gap.");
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
            evidence.addProperty(
                    "vanillaMonumentConfiguration", "configuration/vanilla-monument.json");
            evidence.addProperty(
                    "vanillaMonumentConfigurationSha256", FoundationFiles.sha256(config));
            FoundationFiles.writeRecord(data.resolve("investigation-inputs.json"), evidence);
            return evidence;
        } catch (Exception failure) {
            throw new IllegalStateException("Cannot archive terrain investigation inputs", failure);
        }
    }

    private static JsonArray modelResources(MinecraftServer server) throws java.io.IOException {
        JsonArray result = new JsonArray();
        for (String name :
                java.util.List.of(
                        "minecraft:dimension_type/overworld.json",
                        "terrarium_expanded:worldgen/noise_settings/earth_overworld.json")) {
            ResourceLocation id = ResourceLocation.parse(name);
            var resource =
                    server.getResourceManager()
                            .getResource(id)
                            .orElseThrow(() ->
                                    new java.io.IOException(
                                            "Missing effective model resource " + name));
            try (var input = resource.open()) {
                byte[] bytes = input.readAllBytes();
                JsonObject record = new JsonObject();
                record.addProperty("resource", "/data/" + id.getNamespace() + "/" + id.getPath());
                record.addProperty("sha256", SharedProductionIdentity.sha256(bytes));
                record.addProperty("bytes", bytes.length);
                record.addProperty("packId", resource.sourcePackId());
                result.add(record);
            }
        }
        return result;
    }

    private static Path captureProvenance(MinecraftServer server, RegionBounds bounds, Path data)
            throws Exception {
        Path output = data.resolve("source-provenance.json.gz");
        Gson json = new GsonBuilder().serializeNulls().create();
        var caches = EarthSamplingFacade.LocalTileCaches.hotPathCaches(16);
        int width = bounds.maxXExclusive() - bounds.minX();
        int depth = bounds.maxZExclusive() - bounds.minZ();
        int xSamples = Math.min(64, width), zSamples = Math.min(64, depth);
        int completed = 0, failed = 0;
        try (var writer =
                new JsonWriter(
                        new OutputStreamWriter(
                                new GZIPOutputStream(Files.newOutputStream(output)),
                                StandardCharsets.UTF_8))) {
            writer.beginObject();
            writer.name("schemaVersion").value(1);
            writer.name("phase").value(TerrainSampleProvenance.PHASE);
            writer.name("snapshotTick").value(server.getTickCount());
            writer.name("snapshotGameTime").value(server.overworld().getGameTime());
            writer.name("bounds");
            json.toJson(bounds.toJson().get("interior"), writer);
            writer.name("sampling").beginObject();
            writer.name("maxSamples").value(4096);
            writer.name("maxSamplesPerAxis").value(64);
            writer.name("sampleCount").value(xSamples * zSamples);
            writer.name("selection")
                    .value(
                            "Evenly spaced integer columns on each scored axis, including both edges. Unselected columns are unobserved, never inferred.");
            writer.endObject();
            writer.name("blockEvidencePath").value("data/columns.json.gz");
            writer.name("identityPolicy")
                    .value(
                            "pngSha256 hashes the bytes decoded into the exact sampled tile object, not a candidate cache inventory. Null means no hash was recorded; source URL is not instrumented.");
            writer.name("sourceValuePolicy")
                    .value(
                            "rawMeters is the decoded primary-source value at primarySource.pixelX/pixelY before recovery. Production seam correction can change that pixel from projectedPixelX/projectedPixelY; seamPixelPatched records this explicitly.");
            writer.name("limitations").beginArray();
            writer.value(
                    "This is a new production-sampler replay after generation. It is not a trace of original chunk-generation consumption or original recovery decisions.");
            writer.value(
                    "Replay may request additional source tiles and update sampling diagnostics. Its fresh local recovery memo is separate from generation; immutable source bytes must be retained for later comparisons.");
            writer.value(
                    "Raw elevation zero is a numeric source value, not an independently verified ocean or no-data classification. Final generated blocks and their snapshot tick remain in blockEvidencePath.");
            writer.endArray();
            writer.name("columns").beginArray();
            for (int zi = 0; zi < zSamples; zi++) {
                int z = bounds.minZ() + sampleOffset(zi, zSamples, depth);
                for (int xi = 0; xi < xSamples; xi++) {
                    int x = bounds.minX() + sampleOffset(xi, xSamples, width);
                    JsonObject column;
                    try {
                        TerrainSampleProvenance replay =
                                EarthSamplingFacade.replayTerrainSample(x, z, caches);
                        column = json.toJsonTree(replay).getAsJsonObject();
                        int reference = TerrainService.terrainYAtXZ(x, z);
                        column.addProperty("sourceReferenceTerrainY", reference);
                        column.addProperty(
                                "sourceReferenceEffectiveSolidTopY",
                                TerrainService.effectiveSolidTopYAtXZ(x, z));
                        column.addProperty(
                                "matchesSourceReferenceTerrainY",
                                replay.terrainY() != null && replay.terrainY() == reference);
                        column.addProperty("status", "passed");
                        completed++;
                    } catch (RuntimeException unavailable) {
                        column = new JsonObject();
                        column.addProperty("x", x);
                        column.addProperty("z", z);
                        column.addProperty("phase", TerrainSampleProvenance.PHASE);
                        column.addProperty("status", "failed");
                        column.addProperty("reasonCode", "source-provenance-replay-failed");
                        column.addProperty(
                                "explanation",
                                unavailable.getClass().getSimpleName()
                                        + ": "
                                        + unavailable.getMessage());
                        failed++;
                    }
                    json.toJson(column, writer);
                }
            }
            writer.endArray();
            writer.name("completedSamples").value(completed);
            writer.name("failedSamples").value(failed);
            writer.name("status")
                    .value(failed == 0 ? "passed" : completed == 0 ? "failed" : "partial");
            writer.endObject();
        }
        return output;
    }

    static int sampleOffset(int index, int samples, int length) {
        return samples <= 1 ? 0 : (int) ((long) index * (length - 1) / (samples - 1));
    }

    static Integer mappedWaterSurface(
            int solidTopY, int seaLevel, boolean ocean, Integer inlandWaterY) {
        return MappedWaterPolicy.mappedWaterSurface(solidTopY, seaLevel, ocean, inlandWaterY);
    }

    static int permittedWaterCeiling(
            int solidTopY, Integer mappedSurface, int minY, int maxYExclusive) {
        return MappedWaterPolicy.permittedWaterCeiling(
                solidTopY, mappedSurface, minY, maxYExclusive);
    }

    static Integer oceanRepairSeedSurface(
            int solidTopY, int seaLevel, boolean ocean, int minY, int maxYExclusive) {
        return MappedWaterPolicy.oceanRepairSeedSurface(
                solidTopY, seaLevel, ocean, minY, maxYExclusive);
    }

    static Integer inlandBandMin(int solidTopY, Integer inlandWaterY, int minY, int maxYExclusive) {
        return MappedWaterPolicy.inlandBandMin(solidTopY, inlandWaterY, minY, maxYExclusive);
    }

    static JsonObject vanillaMonumentConfiguration(MinecraftServer server) throws Exception {
        var ops = RegistryOps.create(JsonOps.INSTANCE, server.registryAccess());
        var structure =
                server.registryAccess()
                        .lookupOrThrow(Registries.STRUCTURE)
                        .getOrThrow(
                                ResourceKey.create(
                                        Registries.STRUCTURE,
                                        ResourceLocation.withDefaultNamespace("monument")))
                        .value();
        var set =
                server.registryAccess()
                        .lookupOrThrow(Registries.STRUCTURE_SET)
                        .getOrThrow(
                                ResourceKey.create(
                                        Registries.STRUCTURE_SET,
                                        ResourceLocation.withDefaultNamespace("ocean_monuments")))
                        .value();
        JsonObject record = new JsonObject();
        record.addProperty("schemaVersion", 1);
        record.addProperty("snapshotTick", server.getTickCount());
        record.add("structure", Structure.DIRECT_CODEC.encodeStart(ops, structure).getOrThrow());
        record.add("structureSet", StructureSet.DIRECT_CODEC.encodeStart(ops, set).getOrThrow());
        JsonArray tags = new JsonArray();
        server
                .registryAccess()
                .lookupOrThrow(Registries.BIOME)
                .getOrThrow(BiomeTags.HAS_OCEAN_MONUMENT)
                .stream()
                .map(h -> h.unwrapKey().orElseThrow().location().toString())
                .sorted()
                .forEach(tags::add);
        record.add("resolvedMonumentBiomes", tags);
        JsonArray ocean = new JsonArray();
        server
                .registryAccess()
                .lookupOrThrow(Registries.BIOME)
                .getOrThrow(BiomeTags.IS_OCEAN)
                .stream()
                .map(h -> h.unwrapKey().orElseThrow().location().toString())
                .sorted()
                .forEach(ocean::add);
        record.add("resolvedOceanBiomes", ocean);
        JsonArray resources = new JsonArray();
        for (String path :
                new String[] {
                    "worldgen/structure_set/ocean_monuments.json",
                    "worldgen/structure/monument.json",
                    "tags/worldgen/biome/has_structure/ocean_monument.json",
                    "tags/worldgen/biome/is_ocean.json"
                }) {
            ResourceLocation id = ResourceLocation.withDefaultNamespace(path);
            for (var resource : server.getResourceManager().getResourceStack(id)) {
                JsonObject item = new JsonObject();
                item.addProperty("resource", id.toString());
                item.addProperty("packId", resource.sourcePackId());
                try (var reader = resource.openAsReader()) {
                    item.add("json", JsonParser.parseReader(reader));
                }
                resources.add(item);
            }
        }
        record.add("resourceStack", resources);
        record.addProperty(
                "eligibilityLimit",
                "Surface biome-tag coverage is descriptive; radius and height eligibility remain the actual vanilla monument predicate, not an area-derived expected count.");
        return record;
    }
}
