package com.github.intplex.visualtest;

import com.github.intplex.earth.biome.EcoregionBiomeSource;
import com.github.intplex.earth.terrain.EarthGenerationProfile;
import com.github.intplex.earth.terrain.IncompleteEarthChunk;
import com.google.gson.Gson;
import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import com.mojang.serialization.JsonOps;

import net.minecraft.core.Holder;
import net.minecraft.nbt.CompoundTag;
import net.minecraft.nbt.NbtAccounter;
import net.minecraft.nbt.NbtIo;
import net.minecraft.nbt.NbtOps;
import net.minecraft.resources.Identifier;
import net.minecraft.resources.RegistryOps;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.packs.resources.Resource;
import net.minecraft.world.level.ChunkPos;
import net.minecraft.world.level.biome.Biome;
import net.minecraft.world.level.chunk.ChunkGenerator;
import net.minecraft.world.level.chunk.LevelChunk;
import net.minecraft.world.level.chunk.status.ChunkStatus;
import net.minecraft.world.level.levelgen.Heightmap;
import net.minecraft.world.level.levelgen.NoiseBasedChunkGenerator;

import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.HexFormat;
import java.util.List;
import java.util.Set;
import java.util.TreeSet;

/** Evidence from actual server state; all live-world methods run on the server thread. */
public final class EarthWorldEvidence {
    private static final String PRESET_PATH =
            "data/terrarium_expanded/worldgen/world_preset/earth.json";
    private static final Identifier PRESET_RESOURCE =
            Identifier.fromNamespaceAndPath(
                    "terrarium_expanded", "worldgen/world_preset/earth.json");

    private EarthWorldEvidence() {}

    public static JsonObject inspect(MinecraftServer server, long expectedSeed) {
        return inspect(server, expectedSeed, bundledPreset(), true);
    }

    public static JsonObject inspect(
            MinecraftServer server,
            long expectedSeed,
            JsonObject expectedPreset,
            boolean bundledOnly) {
        ServerLevel level = server.overworld();
        require(level != null, "The actual overworld is missing");
        require(
                server.isDedicatedServer(),
                "The foundation requires the official dedicated-server layout");
        require(
                level.getSeed() == expectedSeed,
                "The actual server seed differs from the requested seed");
        require(
                level.getChunkSource().getGenerator() instanceof NoiseBasedChunkGenerator,
                "The actual overworld generator is not a noise generator");
        NoiseBasedChunkGenerator generator =
                (NoiseBasedChunkGenerator) level.getChunkSource().getGenerator();
        require(
                generator.getBiomeSource() instanceof EcoregionBiomeSource,
                "The actual overworld does not use Terrarium's Earth biome source");
        EcoregionBiomeSource source = (EcoregionBiomeSource) generator.getBiomeSource();
        JsonObject bundled = expectedPreset;
        JsonObject bundledSource =
                bundled.getAsJsonObject("dimensions")
                        .getAsJsonObject("minecraft:overworld")
                        .getAsJsonObject("generator")
                        .getAsJsonObject("biome_source");
        EarthGenerationProfile expectedProfile = decodeProfile(bundledSource);
        require(
                source.generationProfile().equals(expectedProfile),
                "The actual Earth profile differs from the unmodified bundled Earth preset");
        String integration =
                bundledSource.has("biome_integration")
                        ? bundledSource.get("biome_integration").getAsString()
                        : "auto";
        require(
                source.biomeIntegration().serializedName().equals(integration),
                "The active biome integration differs from the request");

        JsonObject encodedGenerator =
                ChunkGenerator.CODEC
                        .encodeStart(
                                RegistryOps.create(JsonOps.INSTANCE, server.registryAccess()),
                                generator)
                        .getOrThrow()
                        .getAsJsonObject();
        verifyGeneratorIds(encodedGenerator);

        JsonObject evidence = new JsonObject();
        evidence.addProperty("requested_preset", "terrarium_expanded:earth");
        evidence.addProperty("actual_seed", Long.toString(level.getSeed()));
        evidence.addProperty("dimension", level.dimension().identifier().toString());
        evidence.addProperty("dedicated_server", server.isDedicatedServer());
        evidence.addProperty("generator_class", generator.getClass().getName());
        evidence.addProperty("biome_source_class", source.getClass().getName());
        evidence.add("generator", encodedGenerator);
        evidence.add("earth_profile", new Gson().toJsonTree(source.generationProfile()));
        evidence.add(
                "profile_options",
                profileOptions(
                        source.generationProfile(), source.biomeIntegration().serializedName()));
        evidence.addProperty(
                "aquifer_mode",
                com.github.intplex.earth.terrain.EarthAquiferMode.from(source.worldgenToggles())
                        .serializedName());
        evidence.add(
                "earth_profile_codec",
                EarthGenerationProfile.CODEC
                        .codec()
                        .encodeStart(JsonOps.INSTANCE, source.generationProfile())
                        .getOrThrow());
        evidence.addProperty("biome_integration", source.biomeIntegration().serializedName());
        evidence.addProperty("resolved_biome_integration", "vanilla");
        evidence.addProperty("dimension_min_y", level.getMinY());
        evidence.addProperty("dimension_height", level.getHeight());
        evidence.addProperty(
                "resolved_max_mountain_y",
                com.github.intplex.earth.EarthGenConfig.activeMaxMountainY());
        evidence.addProperty(
                "generate_structures",
                server.getWorldData().worldGenOptions().generateStructures());

        Set<String> possibleBiomes = new TreeSet<>();
        source.possibleBiomes().forEach(holder -> possibleBiomes.add(vanillaBiomeId(holder)));
        require(!possibleBiomes.isEmpty(), "Earth has no resolved possible biomes");
        evidence.add("resolved_possible_biome_ids", strings(possibleBiomes));
        Set<String> baseBiomes = new TreeSet<>();
        source.baseBiomeMappings()
                .values()
                .forEach(holder -> baseBiomes.add(vanillaBiomeId(holder)));
        require(!baseBiomes.isEmpty(), "Earth has no resolved base biome mappings");
        evidence.add("resolved_base_biome_ids", strings(baseBiomes));

        JsonArray packs = new JsonArray();
        server.getPackRepository()
                .getSelectedPacks()
                .forEach(pack -> {
                    require(
                            !bundledOnly || !pack.getId().startsWith("file/"),
                            "Player datapacks are outside the bundled-default foundation");
                    JsonObject item = new JsonObject();
                    item.addProperty("id", pack.getId());
                    item.addProperty("title", pack.getTitle().getString());
                    packs.add(item);
                });
        evidence.add("loaded_packs", packs);
        JsonArray resources = new JsonArray();
        List<Resource> presetResources =
                server.getResourceManager().getResourceStack(PRESET_RESOURCE);
        require(!presetResources.isEmpty(), "The server has no Earth preset resource");
        for (Resource resource : presetResources) {
            try (InputStream input = resource.open()) {
                byte[] bytes = input.readAllBytes();
                JsonElement content =
                        JsonParser.parseString(new String(bytes, StandardCharsets.UTF_8));
                if (bundledOnly) {
                    require(
                            content.equals(bundled),
                            "A loaded pack overrides the bundled Earth preset");
                }
                JsonObject item = new JsonObject();
                item.addProperty("pack_id", resource.sourcePackId());
                item.addProperty("resource", PRESET_RESOURCE.toString());
                item.addProperty("sha256", sha256(bytes));
                resources.add(item);
            } catch (IOException failure) {
                throw new IllegalStateException("Could not read the loaded Earth preset", failure);
            }
        }
        evidence.add("earth_preset_resources", resources);
        try (InputStream input =
                server.getResourceManager().getResource(PRESET_RESOURCE).orElseThrow().open()) {
            JsonObject resolved =
                    JsonParser.parseString(new String(input.readAllBytes(), StandardCharsets.UTF_8))
                            .getAsJsonObject();
            require(
                    resolved.equals(expectedPreset),
                    "The winning loaded Earth preset differs from the resolved request");
            evidence.add("resolved_preset", resolved);
        } catch (IOException failure) {
            throw new IllegalStateException("Could not read winning Earth resource", failure);
        }
        JsonObject spawn = new JsonObject();
        spawn.addProperty("x", level.getRespawnData().pos().getX());
        spawn.addProperty("y", level.getRespawnData().pos().getY());
        spawn.addProperty("z", level.getRespawnData().pos().getZ());
        evidence.add("spawn", spawn);
        return evidence;
    }

    /**
     * Never requests generation or waits on a chunk future. Safe to poll through official tick
     * waits.
     */
    public static JsonObject inspectFootprint(
            MinecraftServer server, List<ChunkPos> requestedChunks) {
        require(!requestedChunks.isEmpty(), "The foundation footprint is empty");
        ServerLevel level = server.overworld();
        JsonObject evidence = new JsonObject();
        JsonArray chunks = new JsonArray();
        Set<String> sampledBiomes = new TreeSet<>();
        int completed = 0;
        for (ChunkPos pos : requestedChunks) {
            JsonObject item = new JsonObject();
            item.addProperty("x", pos.x);
            item.addProperty("z", pos.z);
            LevelChunk chunk = level.getChunkSource().getChunkNow(pos.x, pos.z);
            boolean generationFailed =
                    chunk != null
                            && ((IncompleteEarthChunk) chunk).terrariumExpanded$generationFailed();
            boolean full =
                    chunk != null
                            && chunk.getPersistedStatus() == ChunkStatus.FULL
                            && !generationFailed;
            item.addProperty("complete", full);
            item.addProperty("generation_failed", generationFailed);
            item.addProperty(
                    "status", chunk == null ? "not_loaded" : chunk.getPersistedStatus().toString());
            if (full) {
                completed++;
                int blockX = pos.getMiddleBlockX();
                int blockZ = pos.getMiddleBlockZ();
                int surfaceY =
                        chunk.getHeight(Heightmap.Types.WORLD_SURFACE, blockX & 15, blockZ & 15);
                JsonArray samples = new JsonArray();
                for (int y : new int[] {surfaceY, 0, -32}) {
                    String biome =
                            vanillaBiomeId(chunk.getNoiseBiome(blockX >> 2, y >> 2, blockZ >> 2));
                    sampledBiomes.add(biome);
                    JsonObject sample = new JsonObject();
                    sample.addProperty("block_x", blockX);
                    sample.addProperty("block_y", y);
                    sample.addProperty("block_z", blockZ);
                    sample.addProperty("biome_id", biome);
                    samples.add(sample);
                }
                item.addProperty("surface_y", surfaceY);
                item.add("stored_biome_samples", samples);
            }
            chunks.add(item);
        }
        evidence.addProperty("requested_chunk_count", requestedChunks.size());
        evidence.addProperty("completed_chunk_count", completed);
        evidence.addProperty("complete", completed == requestedChunks.size());
        evidence.add("chunks", chunks);
        evidence.add("sampled_vanilla_biome_ids", strings(sampledBiomes));
        return evidence;
    }

    /**
     * Reads persisted evidence after the server has saved/closed; seed stays a decimal string in
     * JSON.
     */
    public static JsonObject inspectSavedWorld(Path worldDirectory, long expectedSeed) {
        return inspectSavedWorld(worldDirectory, expectedSeed, bundledPreset());
    }

    public static JsonObject inspectSavedWorld(
            Path worldDirectory, long expectedSeed, JsonObject expectedPreset) {
        try {
            Path levelDat = worldDirectory.resolve("level.dat");
            CompoundTag data =
                    NbtIo.readCompressed(levelDat, NbtAccounter.unlimitedHeap())
                            .getCompound("Data")
                            .orElseThrow(() ->
                                    new IllegalStateException("level.dat has no Data compound"));
            CompoundTag settings =
                    data.getCompound("WorldGenSettings")
                            .orElseThrow(() ->
                                    new IllegalStateException("level.dat has no WorldGenSettings"));
            long seed =
                    settings.getLong("seed")
                            .orElseThrow(
                                    () -> new IllegalStateException("level.dat has no world seed"));
            require(seed == expectedSeed, "The persisted seed differs from the requested seed");
            CompoundTag generatorNbt =
                    settings.getCompoundOrEmpty("dimensions")
                            .getCompoundOrEmpty("minecraft:overworld")
                            .getCompound("generator")
                            .orElseThrow(() ->
                                    new IllegalStateException(
                                            "level.dat has no overworld generator"));
            JsonObject generator =
                    NbtOps.INSTANCE.convertTo(JsonOps.INSTANCE, generatorNbt).getAsJsonObject();
            verifyGeneratorIds(generator);
            JsonObject bundledSource =
                    expectedPreset
                            .getAsJsonObject("dimensions")
                            .getAsJsonObject("minecraft:overworld")
                            .getAsJsonObject("generator")
                            .getAsJsonObject("biome_source");
            EarthGenerationProfile savedProfile =
                    decodeSavedProfile(generatorNbt.getCompoundOrEmpty("biome_source"));
            require(
                    savedProfile.equals(decodeProfile(bundledSource)),
                    "The persisted Earth profile differs from the bundled preset");
            String expectedIntegration =
                    bundledSource.has("biome_integration")
                            ? bundledSource.get("biome_integration").getAsString()
                            : "auto";
            JsonObject savedSource = generator.getAsJsonObject("biome_source");
            String savedIntegration =
                    savedSource.has("biome_integration")
                            ? savedSource.get("biome_integration").getAsString()
                            : "auto";
            require(
                    expectedIntegration.equals(savedIntegration),
                    "The saved biome integration differs from the request");
            JsonObject savedDimensions =
                    NbtOps.INSTANCE
                            .convertTo(
                                    JsonOps.INSTANCE,
                                    settings.getCompound("dimensions")
                                            .orElseThrow(() ->
                                                    new IllegalStateException(
                                                            "level.dat has no dimensions")))
                            .getAsJsonObject();
            JsonObject expectedDimensions = expectedPreset.getAsJsonObject("dimensions");
            require(
                    savedDimensions.keySet().equals(expectedDimensions.keySet()),
                    "Saved dimension IDs differ from the complete requested preset");
            for (String dimension : expectedDimensions.keySet()) {
                JsonObject expected = expectedDimensions.getAsJsonObject(dimension);
                JsonObject saved = savedDimensions.getAsJsonObject(dimension);
                verifySavedSubset(expected.get("type"), saved.get("type"), dimension + ".type");
                if (dimension.equals("minecraft:overworld")) {
                    // The profile codec above compares defaults and normalization (including
                    // endpoint slashes).
                    // Registry IDs and the dimension type are independent of that decoded player
                    // profile.
                    JsonObject expectedGenerator = expected.getAsJsonObject("generator");
                    for (String field : List.of("type", "settings")) {
                        verifySavedSubset(
                                expectedGenerator.get(field),
                                generator.get(field),
                                dimension + ".generator." + field);
                    }
                } else {
                    // Vanilla codecs may persist extra default fields. Every supplied setting must
                    // survive.
                    verifySavedSubset(
                            expected.get("generator"),
                            saved.get("generator"),
                            dimension + ".generator");
                }
            }
            JsonObject savedPacks =
                    NbtOps.INSTANCE
                            .convertTo(
                                    JsonOps.INSTANCE,
                                    data.getCompound("DataPacks")
                                            .orElseThrow(() ->
                                                    new IllegalStateException(
                                                            "level.dat has no saved datapack configuration")))
                            .getAsJsonObject();
            require(
                    savedPacks.has("Enabled") && savedPacks.get("Enabled").isJsonArray(),
                    "Saved datapack configuration has no enabled order");
            JsonObject evidence = new JsonObject();
            evidence.addProperty("level_dat", levelDat.toAbsolutePath().toString());
            evidence.addProperty("saved_seed", Long.toString(seed));
            evidence.add("saved_generator", generator);
            evidence.add("profile_options", profileOptions(savedProfile, savedIntegration));
            evidence.addProperty(
                    "aquifer_mode",
                    com.github.intplex.earth.terrain.EarthAquiferMode.from(
                                    savedProfile.worldgenToggles())
                            .serializedName());
            evidence.add("saved_dimensions", savedDimensions);
            evidence.add("saved_datapacks", savedPacks);
            evidence.add("enabled_packs", savedPacks.getAsJsonArray("Enabled").deepCopy());
            evidence.addProperty(
                    "generate_structures", settings.getBoolean("generate_features").orElseThrow());
            evidence.addProperty("level_dat_sha256", FoundationFiles.sha256(levelDat));
            return evidence;
        } catch (IOException failure) {
            throw new IllegalStateException("Could not verify the retained level.dat", failure);
        }
    }

    private static void verifySavedSubset(JsonElement expected, JsonElement actual, String path) {
        require(expected != null && actual != null, "Missing saved setting " + path);
        if (expected.isJsonObject()) {
            require(actual.isJsonObject(), "Saved setting is not an object: " + path);
            for (var entry : expected.getAsJsonObject().entrySet()) {
                verifySavedSubset(
                        entry.getValue(),
                        actual.getAsJsonObject().get(entry.getKey()),
                        path + "." + entry.getKey());
            }
        } else {
            require(
                    expected.equals(actual),
                    "Saved setting differs at "
                            + path
                            + ": expected "
                            + expected
                            + ", observed "
                            + actual);
        }
    }

    private static void verifyGeneratorIds(JsonObject generator) {
        require(
                "minecraft:noise".equals(generator.get("type").getAsString()),
                "The actual generator ID is not minecraft:noise");
        require(
                "terrarium_expanded:earth_overworld"
                        .equals(generator.get("settings").getAsString()),
                "The actual noise settings are not terrarium_expanded:earth_overworld");
        require(
                "terrarium_expanded:ecoregion_tiles"
                        .equals(
                                generator
                                        .getAsJsonObject("biome_source")
                                        .get("type")
                                        .getAsString()),
                "The actual biome-source ID is not terrarium_expanded:ecoregion_tiles");
    }

    private static EarthGenerationProfile decodeProfile(JsonObject source) {
        return EarthGenerationProfile.CODEC.codec().parse(JsonOps.INSTANCE, source).getOrThrow();
    }

    /**
     * NBT stores boolean fields as bytes; decode their types through the profile codec before JSON
     * presentation.
     */
    static EarthGenerationProfile decodeSavedProfile(CompoundTag source) {
        return EarthGenerationProfile.CODEC.codec().parse(NbtOps.INSTANCE, source).getOrThrow();
    }

    private static JsonObject profileOptions(EarthGenerationProfile profile, String integration) {
        JsonObject options =
                new com.google.gson.GsonBuilder()
                        .setFieldNamingPolicy(
                                com.google.gson.FieldNamingPolicy.LOWER_CASE_WITH_UNDERSCORES)
                        .create()
                        .toJsonTree(profile)
                        .getAsJsonObject();
        options.add("generation", options.remove("worldgen_toggles"));
        for (String mode : List.of("above_sea_height_mode", "below_sea_height_mode")) {
            options.addProperty(
                    mode, options.get(mode).getAsString().toLowerCase(java.util.Locale.ROOT));
        }
        options.addProperty("biome_integration", integration);
        return options;
    }

    private static JsonObject bundledPreset() {
        try (InputStream input =
                EcoregionBiomeSource.class.getResourceAsStream("/" + PRESET_PATH)) {
            require(input != null, "The bundled Earth preset is missing");
            return JsonParser.parseReader(new InputStreamReader(input, StandardCharsets.UTF_8))
                    .getAsJsonObject();
        } catch (IOException failure) {
            throw new IllegalStateException("Could not read the bundled Earth preset", failure);
        }
    }

    private static String vanillaBiomeId(Holder<Biome> biome) {
        Identifier id =
                biome.unwrapKey()
                        .orElseThrow(() ->
                                new IllegalStateException("An unregistered biome was generated"))
                        .identifier();
        require(
                "minecraft".equals(id.getNamespace()),
                "A non-vanilla biome was resolved/generated: " + id);
        return id.toString();
    }

    private static JsonArray strings(Iterable<String> values) {
        JsonArray result = new JsonArray();
        values.forEach(result::add);
        return result;
    }

    private static String sha256(byte[] bytes) {
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(bytes));
        } catch (NoSuchAlgorithmException impossible) {
            throw new AssertionError(impossible);
        }
    }

    private static void require(boolean condition, String message) {
        if (!condition) {
            throw new IllegalStateException(message);
        }
    }
}
