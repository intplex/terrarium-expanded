package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assertions.fail;

import com.github.intplex.earth.EarthGenConfig;
import com.github.intplex.earth.biome.BiomeIntegrationMode;
import com.github.intplex.earth.terrain.EarthGenerationProfile;
import com.github.intplex.earth.terrain.TerrainServices;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.io.ByteArrayInputStream;
import java.nio.file.Files;
import java.nio.file.Path;

class PreviewBiomeResourcesTest {
    @TempDir Path temporary;

    @AfterEach
    void cleanUp() {
        TerrainServices.shutdown();
        EarthGenConfig.setActiveMaxTerrainY(EarthGenConfig.DEFAULT_MAX_MOUNTAIN_Y);
        EarthGenConfig.resetActiveTerrainProfile();
        EarthGenConfig.setActiveZoom(EarthGenConfig.DEFAULT_ZOOM);
    }

    @Test
    void actualVanillaBootstrapResolvesTheWholeCatalogueAndRetainsTheEffectiveCapWithoutAWorld()
            throws Exception {
        EarthGenerationProfile profile = profile();
        TerrainServices.bootstrap(temporary);
        EarthGenConfig.setActiveMaxTerrainY(319);
        TerrainServices.syncEarthProfile(profile);
        PreviewBiomes preview = PreviewBiomes.load(profile, BiomeIntegrationMode.AUTO);
        var identity = preview.identity();
        assertEquals("vanilla", identity.get("effectiveIntegration").getAsString());
        assertEquals(
                "surface-only-no-underground-delegate-v1", identity.get("policy").getAsString());
        assertTrue(identity.getAsJsonArray("registry").size() > 50);
        assertTrue(identity.getAsJsonArray("resolvedMappings").size() > 100);
        assertEquals(2, identity.getAsJsonArray("resources").size());
        assertEquals(64, identity.get("registrySha256").getAsString().length());
        assertEquals(64, identity.get("resolvedMappingsSha256").getAsString().length());
        assertEquals(319, EarthGenConfig.activeMaxTerrainY());
        assertEquals(Math.min(profile.maxMountainY(), 319), EarthGenConfig.activeMaxMountainY());
        try (var files = Files.walk(temporary)) {
            assertFalse(
                    files.anyMatch(path ->
                            path.getFileName().toString().equals("level.dat")
                                    || path.getFileName().toString().endsWith(".mca")));
        }
    }

    @Test
    void unsupportedAddonMappingsFailBeforeRegistryOrResourceWork() {
        var failure =
                assertThrows(
                        IllegalArgumentException.class,
                        () ->
                                PreviewBiomes.load(
                                        profile(),
                                        BiomeIntegrationMode.BIOMES_O_PLENTY,
                                        resource -> {
                                            fail(
                                                    "Unsupported integrations must fail before resource reads");
                                            return null;
                                        }));
        assertTrue(failure.getMessage().contains("only vanilla mappings"));
    }

    @Test
    void missingTemperatureResourceIsAVisibleComponentFailure() {
        var failure =
                assertThrows(
                        IllegalStateException.class,
                        () ->
                                PreviewBiomes.load(
                                        profile(),
                                        BiomeIntegrationMode.VANILLA,
                                        path ->
                                                path.equals(PreviewBiomes.TEMPERATURE_RESOURCE)
                                                        ? null
                                                        : PreviewBiomes.class.getResourceAsStream(
                                                                path)));
        assertTrue(failure.getMessage().contains("Missing surface biome resource"));
        assertTrue(failure.getMessage().contains(PreviewBiomes.TEMPERATURE_RESOURCE));
    }

    @Test
    void truncatedTemperatureBytesFailInsteadOfInventingTemperatures() {
        var failure =
                assertThrows(
                        IllegalStateException.class,
                        () ->
                                PreviewBiomes.load(
                                        profile(),
                                        BiomeIntegrationMode.VANILLA,
                                        path ->
                                                path.equals(PreviewBiomes.TEMPERATURE_RESOURCE)
                                                        ? new ByteArrayInputStream(new byte[8])
                                                        : PreviewBiomes.class.getResourceAsStream(
                                                                path)));
        assertTrue(failure.getMessage().contains("expected=129600 actual=8"));
    }

    private static EarthGenerationProfile profile() {
        return new EarthGenerationProfile(
                EarthGenConfig.DEFAULT_ZOOM,
                EarthGenConfig.DEFAULT_MAX_MOUNTAIN_Y,
                EarthGenConfig.DEFAULT_OCEAN_FLOOR_Y);
    }
}
