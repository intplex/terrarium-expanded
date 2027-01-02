package com.github.intplex.earth.terrain;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.google.gson.JsonElement;
import com.google.gson.JsonParser;
import com.mojang.serialization.JsonOps;

import net.minecraft.nbt.NbtOps;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.nio.file.Files;
import java.nio.file.Path;

class EarthGenerationProfileCodecTest {
    @TempDir Path tempDir;

    @BeforeEach
    @AfterEach
    void shutdown() {
        TerrainServices.resetForTesting();
    }

    @Test
    void legacyValuesAreCapturedAndSavedEvenAfterPropertiesChange() throws Exception {
        legacyConfig(false, 4);
        EarthGenerationProfile migrated = decode("{\"zoom\":10}");
        assertEquals(new InlandWaterSettings(false, 4), migrated.inlandWater());
        var saved =
                EarthGenerationProfile.CODEC
                        .codec()
                        .encodeStart(NbtOps.INSTANCE, migrated)
                        .getOrThrow();

        legacyConfig(true, 12);
        EarthGenerationProfile restored =
                EarthGenerationProfile.CODEC.codec().parse(NbtOps.INSTANCE, saved).getOrThrow();
        assertEquals(migrated, restored);
        TerrainServices.syncEarthProfile(restored);
        assertEquals(
                migrated.inlandWater(),
                TerrainServices.requireContext().terrainRuntimeState().inlandWaterSettings());
        assertEquals(migrated.inlandWater(), restored.withTerrainShape(11, 280, 0).inlandWater());
    }

    @Test
    void explicitSettingsAndPartialObjectsDoNotReadLegacyProperties() throws Exception {
        legacyConfig(false, 3);
        EarthGenerationProfile explicit =
                decode("{\"inland_water\":{\"enabled\":true,\"min_water_months\":8}}");
        assertEquals(new InlandWaterSettings(true, 8), explicit.inlandWater());
        assertEquals(InlandWaterSettings.DEFAULT, decode("{\"inland_water\":{}}").inlandWater());
        assertEquals(
                new InlandWaterSettings(false, 10),
                decode("{\"inland_water\":{\"enabled\":false}}").inlandWater());
    }

    @Test
    void missingLegacyPropertiesResolveToDefaultsAndAreAlwaysEncoded() {
        EarthGenerationProfile defaults = decode("{}");
        assertEquals(InlandWaterSettings.DEFAULT, defaults.inlandWater());
        assertEquals(
                EarthGenerationProfile.DEFAULT_COASTLINE_BASE_URL, defaults.coastlineBaseUrl());
        JsonElement saved =
                EarthGenerationProfile.CODEC
                        .codec()
                        .encodeStart(JsonOps.INSTANCE, defaults)
                        .getOrThrow();
        assertTrue(saved.getAsJsonObject().has("inland_water"));
        assertEquals(
                defaults.coastlineBaseUrl(),
                saved.getAsJsonObject().get("coastline_base_url").getAsString());
        assertEquals(
                defaults,
                EarthGenerationProfile.CODEC.codec().parse(JsonOps.INSTANCE, saved).getOrThrow());
    }

    @Test
    void coastlineUrlSurvivesJsonNbtAndTerrainChanges() {
        EarthGenerationProfile profile =
                decode("{\"coastline_base_url\":\"https://example.org/tiles/coasts///\"}");
        assertEquals("https://example.org/tiles/coasts", profile.coastlineBaseUrl());
        assertEquals(
                profile.coastlineBaseUrl(),
                profile.withTerrainShape(12, 280, 0).coastlineBaseUrl());
        var codec = EarthGenerationProfile.CODEC.codec();
        var json = codec.encodeStart(JsonOps.INSTANCE, profile).getOrThrow();
        var nbt = codec.encodeStart(NbtOps.INSTANCE, profile).getOrThrow();
        assertEquals(profile, codec.parse(JsonOps.INSTANCE, json).getOrThrow());
        assertEquals(profile, codec.parse(NbtOps.INSTANCE, nbt).getOrThrow());
    }

    @Test
    void operatorOverrideDoesNotReplaceTheWorldsSavedUrl() throws Exception {
        Path config =
                Files.createDirectories(tempDir.resolve("config"))
                        .resolve(TerrariumRuntimeConfig.FILE_NAME);
        Files.writeString(config, "tiles.coastline.base_url=https://mirror.example/coastlines/\n");
        TerrainServices.bootstrap(tempDir);
        EarthGenerationProfile profile =
                decode("{\"coastline_base_url\":\"https://example.org/tiles/coasts\"}");
        assertEquals(
                "https://mirror.example/coastlines",
                TerrainServices.runtimeConfig().coastlineBaseUrl(profile));
        var saved =
                EarthGenerationProfile.CODEC
                        .codec()
                        .encodeStart(JsonOps.INSTANCE, profile)
                        .getOrThrow();
        assertEquals(
                "https://example.org/tiles/coasts",
                saved.getAsJsonObject().get("coastline_base_url").getAsString());
    }

    @Test
    void rejectsInvalidCoastlineDirectories() {
        for (String url :
                new String[] {
                    "",
                    "relative/path",
                    "file:///tiles",
                    "https://user@example.org",
                    "https://example.org/?key=value",
                    "https://example.org/#fragment"
                }) {
            assertThrows(
                    IllegalArgumentException.class,
                    () -> decode("{\"coastline_base_url\":\"" + url + "\"}"),
                    url);
        }
    }

    @Test
    void waterTuningFlagsAreIndependentAndSurviveJsonAndNbtRoundTrips() throws Exception {
        legacyConfig(false, 3);
        for (boolean suppression : new boolean[] {false, true}) {
            for (boolean infill : new boolean[] {false, true}) {
                EarthGenerationProfile profile =
                        decode(
                                "{\"inland_water\":{\"enabled\":true,\"min_water_months\":8,"
                                        + "\"water_suppression\":"
                                        + suppression
                                        + ",\"water_infill\":"
                                        + infill
                                        + "}}");
                assertEquals(
                        new InlandWaterSettings(true, 8, suppression, infill),
                        profile.inlandWater());
                JsonElement json =
                        EarthGenerationProfile.CODEC
                                .codec()
                                .encodeStart(JsonOps.INSTANCE, profile)
                                .getOrThrow();
                var nbt =
                        EarthGenerationProfile.CODEC
                                .codec()
                                .encodeStart(NbtOps.INSTANCE, profile)
                                .getOrThrow();
                assertEquals(
                        profile,
                        EarthGenerationProfile.CODEC
                                .codec()
                                .parse(JsonOps.INSTANCE, json)
                                .getOrThrow());
                assertEquals(
                        profile,
                        EarthGenerationProfile.CODEC
                                .codec()
                                .parse(NbtOps.INSTANCE, nbt)
                                .getOrThrow());
                assertEquals(
                        profile.inlandWater(), profile.withTerrainShape(10, 280, 0).inlandWater());
            }
        }
        assertEquals(
                new InlandWaterSettings(false, 10, true, true),
                decode(
                                "{\"inland_water\":{\"enabled\":false,\"water_suppression\":true,\"water_infill\":true}}")
                        .inlandWater());
    }

    @Test
    void missingWaterTuningFlagsUseEnabledDefaultsInLegacyAndPartialProfiles() throws Exception {
        legacyConfig(false, 4);
        assertEquals(new InlandWaterSettings(false, 4, true, true), decode("{}").inlandWater());
        assertEquals(
                new InlandWaterSettings(true, 8, true, true),
                decode("{\"inland_water\":{\"enabled\":true,\"min_water_months\":8}}")
                        .inlandWater());
        assertEquals(
                new InlandWaterSettings(true, 10, false, true),
                decode("{\"inland_water\":{\"water_suppression\":false}}").inlandWater());
        assertEquals(
                new InlandWaterSettings(true, 10, true, false),
                decode("{\"inland_water\":{\"water_infill\":false}}").inlandWater());
        assertEquals(
                new InlandWaterSettings(true, 10, true, true), new InlandWaterSettings(true, 10));
    }

    @Test
    void explicitlyDisabledCorrectionsAreSavedAndRestoredWithoutNewDefaults() throws Exception {
        legacyConfig(true, 12);
        EarthGenerationProfile disabled =
                decode(
                        "{\"terrain_fixes\":\"none\",\"inland_water\":{"
                                + "\"water_suppression\":false,\"water_infill\":false}}");
        assertEquals(EarthGenerationProfile.TERRAIN_FIXES_NONE, disabled.terrainFixes());
        assertEquals(new InlandWaterSettings(true, 10, false, false), disabled.inlandWater());
        JsonElement json =
                EarthGenerationProfile.CODEC
                        .codec()
                        .encodeStart(JsonOps.INSTANCE, disabled)
                        .getOrThrow();
        assertEquals("none", json.getAsJsonObject().get("terrain_fixes").getAsString());
        var waterJson = json.getAsJsonObject().getAsJsonObject("inland_water");
        assertFalse(waterJson.get("water_suppression").getAsBoolean());
        assertFalse(waterJson.get("water_infill").getAsBoolean());
        var nbt =
                EarthGenerationProfile.CODEC
                        .codec()
                        .encodeStart(NbtOps.INSTANCE, disabled)
                        .getOrThrow();

        legacyConfig(false, 3);
        assertEquals(
                disabled,
                EarthGenerationProfile.CODEC.codec().parse(JsonOps.INSTANCE, json).getOrThrow());
        assertEquals(
                disabled,
                EarthGenerationProfile.CODEC.codec().parse(NbtOps.INSTANCE, nbt).getOrThrow());
        EarthGenerationProfile reshaped = disabled.withTerrainShape(10, 280, 0);
        assertEquals(EarthGenerationProfile.TERRAIN_FIXES_NONE, reshaped.terrainFixes());
        assertEquals(disabled.inlandWater(), reshaped.inlandWater());
    }

    @Test
    void explicitInvalidValuesFailInsteadOfUsingLegacyFallback() {
        for (String invalid :
                new String[] {
                    "{\"min_water_months\":0}",
                    "{\"min_water_months\":13}",
                    "{\"min_water_months\":\"ten\"}",
                    "{\"enabled\":\"yes\"}",
                    "{\"water_suppression\":\"yes\"}",
                    "{\"water_infill\":\"yes\"}",
                    "false"
                }) {
            assertTrue(
                    EarthGenerationProfile.CODEC
                            .codec()
                            .parse(
                                    JsonOps.INSTANCE,
                                    JsonParser.parseString("{\"inland_water\":" + invalid + "}"))
                            .error()
                            .isPresent(),
                    invalid);
        }
    }

    @Test
    void isolatedColumnFixDefaultsOnAndUnknownLegacySelectionsStayOff() {
        assertEquals(
                EarthGenerationProfile.TERRAIN_FIXES_ISOLATED_COLUMNS, decode("{}").terrainFixes());
        assertEquals(
                EarthGenerationProfile.TERRAIN_FIXES_NONE,
                decode("{\"terrain_fixes\":\"\"}").terrainFixes());
        assertEquals(
                EarthGenerationProfile.TERRAIN_FIXES_NONE,
                decode("{\"terrain_fixes\":\"unimplemented-legacy-selection\"}").terrainFixes());
        EarthGenerationProfile selected = decode("{\"terrain_fixes\":\" ISOLATED_COLUMNS \"}");
        assertEquals(
                EarthGenerationProfile.TERRAIN_FIXES_ISOLATED_COLUMNS, selected.terrainFixes());
        assertEquals(InlandWaterSettings.DEFAULT, selected.inlandWater());
        JsonElement json =
                EarthGenerationProfile.CODEC
                        .codec()
                        .encodeStart(JsonOps.INSTANCE, selected)
                        .getOrThrow();
        var nbt =
                EarthGenerationProfile.CODEC
                        .codec()
                        .encodeStart(NbtOps.INSTANCE, selected)
                        .getOrThrow();
        assertEquals(
                selected,
                EarthGenerationProfile.CODEC.codec().parse(JsonOps.INSTANCE, json).getOrThrow());
        assertEquals(
                selected,
                EarthGenerationProfile.CODEC.codec().parse(NbtOps.INSTANCE, nbt).getOrThrow());
    }

    @Test
    void legacyOutOfRangeValuesKeepTheirOldClampingBehavior() throws Exception {
        legacyConfig(false, 99);
        assertEquals(new InlandWaterSettings(false, 12), decode("{}").inlandWater());
    }

    private static EarthGenerationProfile decode(String json) {
        return EarthGenerationProfile.CODEC
                .codec()
                .parse(JsonOps.INSTANCE, JsonParser.parseString(json))
                .getOrThrow();
    }

    private void legacyConfig(boolean enabled, int months) throws Exception {
        TerrainServices.shutdown();
        Path configDir = Files.createDirectories(tempDir.resolve("config"));
        Files.writeString(
                configDir.resolve(TerrariumRuntimeConfig.FILE_NAME),
                "inland_water.enabled="
                        + enabled
                        + "\ninland_water.min_water_months="
                        + months
                        + "\n");
        TerrainServices.bootstrap(tempDir);
    }
}
