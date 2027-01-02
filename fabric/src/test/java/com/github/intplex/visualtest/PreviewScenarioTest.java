package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import net.minecraft.SharedConstants;
import net.minecraft.server.Bootstrap;

import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;

class PreviewScenarioTest {
    @TempDir Path temporary;
    private final Path project = projectRoot();

    @BeforeAll
    static void bootstrap() {
        SharedConstants.tryDetectVersion();
        Bootstrap.bootStrap();
    }

    @Test
    void bundledAutoResolvesToVanillaWithoutExecutingTemplateEvidence() throws Exception {
        JsonObject request = request("bundled-defaults");
        request.addProperty("seed", "9007199254740993");
        request.add("expectations", new JsonArray());
        PreviewScenario preview = load(request);
        assertEquals("9007199254740993", preview.scenario().seed());
        assertEquals(9007199254740993L, preview.scenario().seedLong());
        assertEquals("auto", preview.requestedIntegration());
        assertEquals("vanilla", preview.effectiveIntegration());
        assertEquals(request.get("captures"), preview.scenario().captures());
        assertEquals(-64, preview.minY());
        assertEquals(384, preview.height());
        assertEquals(319, preview.maxTerrainY());
        JsonObject effective = preview.effectiveSettings();
        assertEquals(63, effective.get("sea_level").getAsInt());
        assertEquals(0, effective.get("ocean_floor_y").getAsInt());
        assertTrue(effective.getAsJsonObject("inland_water").get("enabled").getAsBoolean());
        assertEquals(
                10, effective.getAsJsonObject("inland_water").get("min_water_months").getAsInt());
        assertEquals(6, effective.getAsJsonObject("generation").size());
        assertEquals(
                preview.profile(),
                com.github.intplex.earth.terrain.EarthGenerationProfile.CODEC
                        .codec()
                        .parse(com.mojang.serialization.JsonOps.INSTANCE, effective)
                        .getOrThrow());
    }

    @Test
    void overridesUseTheProductionCodecAndPreserveUnchangedNestedDefaults() throws Exception {
        JsonObject request = request("gibraltar-z10-vanilla");
        JsonObject overrides =
                request.getAsJsonObject("settings").getAsJsonObject("presetOverrides");
        overrides.addProperty("max_mountain_y", 600);
        overrides.addProperty("sea_level", 80);
        overrides.addProperty("ocean_floor_y", 7);
        JsonObject water = new JsonObject();
        water.addProperty("enabled", false);
        water.addProperty("min_water_months", 4);
        overrides.add("inland_water", water);
        PreviewScenario preview = load(request);
        assertEquals(80, preview.profile().seaLevel());
        assertEquals(600, preview.profile().maxMountainY());
        assertEquals(7, preview.profile().oceanFloorY());
        assertFalse(preview.profile().inlandWater().enabled());
        JsonObject resolvedWater =
                ScenarioDefinition.profile(preview.scenario().resolvedPreset())
                        .getAsJsonObject("inland_water");
        assertTrue(resolvedWater.get("water_suppression").getAsBoolean());
        assertTrue(resolvedWater.get("water_infill").getAsBoolean());
        assertEquals(319, preview.effectiveSettings().get("max_mountain_y").getAsInt());
        assertEquals(600, preview.effectiveSettings().get("requested_max_mountain_y").getAsInt());
        JsonObject expectedBounds =
                RegionBounds.resolve(request.getAsJsonObject("region"), 10)
                        .toJson()
                        .getAsJsonObject("interior");
        assertEquals(expectedBounds, preview.blockBounds());
    }

    @Test
    void relativePresetFileKeepsExactResolvedBytesAndNonDefaultWaterSettings() throws Exception {
        JsonObject request = request("gibraltar-z10-vanilla");
        JsonObject preset =
                JsonParser.parseString(
                                Files.readString(
                                        project.resolve(
                                                "datapacks/server-earth/"
                                                        + ScenarioDefinition.PRESET_PATH)))
                        .getAsJsonObject();
        JsonObject source = ScenarioDefinition.profile(preset);
        source.addProperty("biome_integration", "vanilla");
        source.addProperty("sea_level", 81);
        source.getAsJsonObject("inland_water").addProperty("water_infill", false);
        Path folder = Files.createDirectory(temporary.resolve("presets"));
        byte[] bytes = ("\n" + preset + "\n\n").getBytes(StandardCharsets.UTF_8);
        Files.write(folder.resolve("custom.json"), bytes);
        JsonObject settings = request.getAsJsonObject("settings");
        settings.remove("base");
        settings.remove("presetOverrides");
        settings.addProperty("presetFile", "presets/custom.json");
        PreviewScenario preview = load(request);
        assertArrayEquals(bytes, preview.resolvedPresetBytes());
        assertEquals(81, preview.seaLevel());
        assertFalse(
                ScenarioDefinition.profile(preview.scenario().resolvedPreset())
                        .getAsJsonObject("inland_water")
                        .get("water_infill")
                        .getAsBoolean());
        assertEquals("vanilla", preview.effectiveIntegration());
    }

    @Test
    void previewRejectsUnsupportedInputsBeforeAnySampling() throws Exception {
        JsonObject request = request("gibraltar-z10-vanilla");
        request.getAsJsonObject("settings")
                .getAsJsonObject("presetOverrides")
                .addProperty("biome_integration", "biomes_o_plenty");
        assertTrue(
                assertThrows(ScenarioDefinition.ConfigurationException.class, () -> load(request))
                        .getMessage()
                        .contains("integration"));
        JsonObject packs = request("gibraltar-z10-vanilla");
        JsonObject pack = new JsonObject();
        pack.addProperty("id", "custom");
        pack.addProperty("path", "does-not-exist");
        packs.getAsJsonArray("additionalDatapacks").add(pack);
        assertTrue(
                assertThrows(ScenarioDefinition.ConfigurationException.class, () -> load(packs))
                        .getMessage()
                        .contains("additional datapacks"));
        JsonObject expectedFailure = request("invalid-player-option");
        assertTrue(
                assertThrows(
                                ScenarioDefinition.ConfigurationException.class,
                                () -> load(expectedFailure))
                        .getMessage()
                        .contains("expected-startup-failure"));
    }

    @Test
    void heightCapRejectsAnImpossibleEffectiveSeaLevelAndSchemasStillApply() throws Exception {
        JsonObject request = request("gibraltar-z10-vanilla");
        JsonObject overrides =
                request.getAsJsonObject("settings").getAsJsonObject("presetOverrides");
        overrides.addProperty("sea_level", 350);
        overrides.addProperty("max_mountain_y", 600);
        assertTrue(
                assertThrows(IllegalArgumentException.class, () -> load(request))
                        .getMessage()
                        .contains("height cap"));
        overrides.addProperty("sea_level", 300);
        assertEquals(300, load(request).seaLevel());
        assertEquals(319, load(request).effectiveSettings().get("max_mountain_y").getAsInt());
        request.addProperty("seed", "9223372036854775808");
        assertThrows(ScenarioDefinition.ConfigurationException.class, () -> load(request));
        request.addProperty("seed", "1");
        overrides.addProperty("sea_level", 63);
        overrides.addProperty("unsupported_option", true);
        assertThrows(ScenarioDefinition.ConfigurationException.class, () -> load(request));
    }

    @Test
    void aValidPlayerPresetWithAnotherDimensionOrNoiseKeyIsExplicitlyUnsupported()
            throws Exception {
        JsonObject preset =
                JsonParser.parseString(
                                Files.readString(
                                        project.resolve(
                                                "datapacks/server-earth/"
                                                        + ScenarioDefinition.PRESET_PATH)))
                        .getAsJsonObject();
        ScenarioDefinition.profile(preset).addProperty("biome_integration", "vanilla");
        JsonObject request = request("gibraltar-z10-vanilla");
        JsonObject settings = request.getAsJsonObject("settings");
        settings.remove("base");
        settings.remove("presetOverrides");
        settings.addProperty("presetFile", "unsupported.json");
        JsonObject overworld =
                preset.getAsJsonObject("dimensions").getAsJsonObject("minecraft:overworld");
        overworld.addProperty("type", "minecraft:overworld_caves");
        Files.writeString(temporary.resolve("unsupported.json"), preset.toString());
        assertTrue(
                assertThrows(IllegalArgumentException.class, () -> load(request))
                        .getMessage()
                        .contains("dimension type"));
        overworld.addProperty("type", "minecraft:overworld");
        overworld.getAsJsonObject("generator").addProperty("settings", "minecraft:overworld");
        Files.writeString(temporary.resolve("unsupported.json"), preset.toString());
        assertTrue(
                assertThrows(IllegalArgumentException.class, () -> load(request))
                        .getMessage()
                        .contains("noise settings key"));
        overworld
                .getAsJsonObject("generator")
                .addProperty("settings", PreviewScenario.NOISE_SETTINGS);
        overworld.getAsJsonObject("generator").addProperty("unknown_setting", true);
        Files.writeString(temporary.resolve("unsupported.json"), preset.toString());
        assertThrows(ScenarioDefinition.ConfigurationException.class, () -> load(request));
    }

    private PreviewScenario load(JsonObject request) throws Exception {
        Path source = temporary.resolve("scenario.json");
        Files.writeString(source, request.toString());
        return PreviewScenario.load(source, project);
    }

    private JsonObject request(String id) throws Exception {
        return JsonParser.parseString(
                        Files.readString(
                                project.resolve(
                                        "fabric/src/gametest/resources/scenarios/" + id + ".json")))
                .getAsJsonObject();
    }

    private static Path projectRoot() {
        Path result = Path.of("").toAbsolutePath();
        while (result != null && !Files.isDirectory(result.resolve("datapacks/server-earth"))) {
            result = result.getParent();
        }
        return java.util.Objects.requireNonNull(result);
    }
}
