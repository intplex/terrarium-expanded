package com.github.intplex.visualtest;

import com.github.intplex.earth.EarthGenConfig;
import com.github.intplex.earth.biome.BiomeIntegrationMode;
import com.github.intplex.earth.terrain.EarthGenerationProfile;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import com.google.gson.JsonPrimitive;
import com.mojang.serialization.JsonOps;

import net.minecraft.SharedConstants;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Path;

/** Validated standalone subset of the shared scenario/preset resolver. No world is constructed. */
final class PreviewScenario {
    static final String NOISE_SETTINGS = "terrarium_expanded:earth_overworld";
    static final String DIMENSION_RESOURCE = "/data/minecraft/dimension_type/overworld.json";
    static final String NOISE_RESOURCE =
            "/data/terrarium_expanded/worldgen/noise_settings/earth_overworld.json";

    private final ScenarioDefinition scenario;
    private final EarthGenerationProfile profile;
    private final BiomeIntegrationMode requestedIntegration;
    private final int minY;
    private final int height;
    private final JsonObject dimension;
    private final JsonObject noise;

    private PreviewScenario(
            ScenarioDefinition scenario,
            EarthGenerationProfile profile,
            BiomeIntegrationMode requestedIntegration,
            JsonObject dimension,
            JsonObject noise) {
        this.scenario = scenario;
        this.profile = profile;
        this.requestedIntegration = requestedIntegration;
        this.dimension = dimension.deepCopy();
        this.noise = noise.deepCopy();
        this.minY = dimension.get("min_y").getAsInt();
        this.height = dimension.get("height").getAsInt();
    }

    static PreviewScenario load(Path scenarioPath, Path projectRoot) throws IOException {
        ScenarioDefinition scenario = ScenarioDefinition.loadPreview(scenarioPath, projectRoot);
        JsonObject overworld =
                scenario.resolvedPreset()
                        .getAsJsonObject("dimensions")
                        .getAsJsonObject("minecraft:overworld");
        require(
                "minecraft:overworld".equals(overworld.get("type").getAsString()),
                "Preview requires the vanilla minecraft:overworld dimension type");
        JsonObject generator = overworld.getAsJsonObject("generator");
        require(
                "minecraft:noise".equals(generator.get("type").getAsString()),
                "Preview requires the vanilla noise generator");
        require(
                generator.get("settings").isJsonPrimitive()
                        && NOISE_SETTINGS.equals(generator.get("settings").getAsString()),
                "Preview requires noise settings key " + NOISE_SETTINGS);
        JsonObject source = generator.getAsJsonObject("biome_source");
        require(
                "terrarium_expanded:ecoregion_tiles".equals(source.get("type").getAsString()),
                "Preview requires the production Earth ecoregion biome source");

        EarthGenerationProfile profile;
        BiomeIntegrationMode integration;
        try {
            profile =
                    EarthGenerationProfile.CODEC
                            .codec()
                            .parse(JsonOps.INSTANCE, source)
                            .getOrThrow();
            integration =
                    BiomeIntegrationMode.CODEC
                            .parse(
                                    JsonOps.INSTANCE,
                                    source.has("biome_integration")
                                            ? source.get("biome_integration")
                                            : new JsonPrimitive("auto"))
                            .getOrThrow();
        } catch (RuntimeException invalid) {
            throw new IllegalArgumentException(
                    "Preview could not decode the production Earth profile: "
                            + invalid.getMessage(),
                    invalid);
        }
        require(
                integration == BiomeIntegrationMode.VANILLA
                        || scenario.bundled() && integration == BiomeIntegrationMode.AUTO,
                "Preview supports bundled auto resolved to vanilla or explicit vanilla integration; requested "
                        + integration.serializedName());

        JsonObject dimension = resource(DIMENSION_RESOURCE);
        JsonObject noise = resource(NOISE_RESOURCE);
        int minY = dimension.get("min_y").getAsInt();
        int height = dimension.get("height").getAsInt();
        require(
                minY == EarthGenConfig.MIN_Y
                        && height == 384
                        && dimension.get("logical_height").getAsInt() == 384,
                "Preview requires the validated vanilla overworld vertical range min_y=-64, height=384, logical_height=384");
        JsonObject noiseRange = noise.getAsJsonObject("noise");
        require(
                noiseRange.get("min_y").getAsInt() == minY
                        && noiseRange.get("height").getAsInt() == height,
                "Preview noise-settings range does not match the validated overworld dimension");
        require(
                "minecraft:stone"
                                .equals(
                                        noise.getAsJsonObject("default_block")
                                                .get("Name")
                                                .getAsString())
                        && "minecraft:water"
                                .equals(
                                        noise.getAsJsonObject("default_fluid")
                                                .get("Name")
                                                .getAsString()),
                "Preview requires vanilla stone and water defaults in the Earth noise settings");
        int cap = EarthGenConfig.maxTerrainYFromVerticalRange(minY, height);
        require(
                profile.seaLevel() < Math.min(profile.maxMountainY(), cap),
                "Preview sea level must be below the effective mountain height after the dimension height cap "
                        + cap);
        return new PreviewScenario(scenario, profile, integration, dimension, noise);
    }

    ScenarioDefinition scenario() {
        return scenario;
    }

    EarthGenerationProfile profile() {
        return profile;
    }

    String requestedIntegration() {
        return requestedIntegration.serializedName();
    }

    String effectiveIntegration() {
        return BiomeIntegrationMode.VANILLA.serializedName();
    }

    int seaLevel() {
        return profile.seaLevel();
    }

    int minY() {
        return minY;
    }

    int height() {
        return height;
    }

    int maxTerrainY() {
        return EarthGenConfig.maxTerrainYFromVerticalRange(minY, height);
    }

    byte[] resolvedPresetBytes() {
        return scenario.resolvedPresetBytes();
    }

    JsonObject blockBounds() {
        return RegionBounds.resolve(scenario.region(), profile.zoom())
                .toJson()
                .getAsJsonObject("interior")
                .deepCopy();
    }

    JsonObject effectiveSettings() {
        JsonObject result =
                EarthGenerationProfile.CODEC
                        .codec()
                        .encodeStart(JsonOps.INSTANCE, profile)
                        .getOrThrow()
                        .getAsJsonObject();
        // Optional codec fields omit defaults when encoding a saved preset. An
        // effective-settings receipt must expose the actual decoded values.
        result.addProperty("zoom", profile.zoom());
        result.addProperty("sea_level", profile.seaLevel());
        result.addProperty("ocean_floor_y", profile.oceanFloorY());
        result.addProperty(
                "below_sea_height_mode", profile.belowSeaHeightMode().getSerializedName());
        result.addProperty(
                "above_sea_height_mode", profile.aboveSeaHeightMode().getSerializedName());
        result.addProperty("terrain_base_url", profile.terrainBaseUrl());
        result.addProperty("biomes_base_url", profile.biomesBaseUrl());
        result.addProperty("surface_water_base_url", profile.surfaceWaterBaseUrl());
        result.addProperty("coastline_base_url", profile.coastlineBaseUrl());
        result.addProperty("terrain_fixes", profile.terrainFixes());
        result.addProperty("world_border", profile.worldBorder());
        result.addProperty("spawn_latitude", profile.spawnLatitude());
        result.addProperty("spawn_longitude", profile.spawnLongitude());
        var toggles = profile.worldgenToggles();
        JsonObject generation = new JsonObject();
        generation.addProperty("caves", toggles.caves());
        generation.addProperty("canyons", toggles.canyons());
        generation.addProperty("extra_underground", toggles.extraUnderground());
        generation.addProperty("aquifers", toggles.aquifers());
        generation.addProperty("lava_aquifers", toggles.lavaAquifers());
        generation.addProperty("villages", toggles.villages());
        result.add("generation", generation);
        var water = profile.inlandWater();
        JsonObject inland = new JsonObject();
        inland.addProperty("enabled", water.enabled());
        inland.addProperty("min_water_months", water.minWaterMonths());
        inland.addProperty("water_suppression", water.waterSuppression());
        inland.addProperty("water_infill", water.waterInfill());
        result.add("inland_water", inland);
        result.addProperty("requested_max_mountain_y", profile.maxMountainY());
        result.addProperty("max_mountain_y", Math.min(profile.maxMountainY(), maxTerrainY()));
        result.addProperty("requested_biome_integration", requestedIntegration());
        result.addProperty("biome_integration", effectiveIntegration());
        result.addProperty("seed", scenario.seed());
        result.addProperty(
                "generate_structures",
                scenario.serverProperties().get("generate-structures").getAsBoolean());
        result.addProperty("dimension_type", "minecraft:overworld");
        result.addProperty("min_y", minY());
        result.addProperty("height", height());
        result.addProperty("max_terrain_y", maxTerrainY());
        result.addProperty("noise_settings", NOISE_SETTINGS);
        result.addProperty("minecraft_version", SharedConstants.getCurrentVersion().getName());
        result.add("dimension", dimension.deepCopy());
        result.add("noise_range", noise.getAsJsonObject("noise").deepCopy());
        result.addProperty("preset_source", scenario.effectivePresetSource());
        return result;
    }

    private static JsonObject resource(String path) throws IOException {
        try (var input = PreviewScenario.class.getResourceAsStream(path)) {
            if (input == null) {
                throw new IOException(
                        "Preview runtime is missing required registry resource " + path);
            }
            return JsonParser.parseString(new String(input.readAllBytes(), StandardCharsets.UTF_8))
                    .getAsJsonObject();
        }
    }

    private static void require(boolean condition, String message) {
        if (!condition) {
            throw new IllegalArgumentException(message);
        }
    }
}
