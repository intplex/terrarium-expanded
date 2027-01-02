package com.github.intplex.earth.terrain;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNotSame;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.github.intplex.earth.EarthGenConfig;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;

class TerrainServicesRuntimeContextTest {
    @TempDir Path tempDir;

    @AfterEach
    void tearDown() {
        TerrainServices.resetForTesting();
    }

    @Test
    void profileSwitchRebuildsRuntimeContext() {
        TerrainServices.bootstrap(tempDir);
        EarthRuntimeContext initial = TerrainServices.requireContext();

        TerrainServices.syncEarthSettings(
                EarthGenConfig.DEFAULT_ZOOM + 1,
                EarthGenConfig.DEFAULT_MAX_MOUNTAIN_Y,
                EarthGenConfig.DEFAULT_OCEAN_FLOOR_Y);

        EarthRuntimeContext switched = TerrainServices.requireContext();
        assertNotSame(initial, switched);
    }

    @Test
    void lakeDecisionsAreBoundedClearedAndIsolatedBetweenProfiles() {
        TerrainServices.bootstrap(tempDir);
        EarthRuntimeContext initial = TerrainServices.requireContext();
        InlandLakeResolver resolver = initial.terrainRuntimeState().inlandLakeResolver();
        resolver.resolve(
                1,
                1,
                (x, z) ->
                        new EarthSamplingResult.TerrainProbe(
                                true, 90, false, x >= 0 && x < 10 && z >= 0 && z < 10, true));
        assertTrue(resolver.currentWeightBytes() > 0);
        assertTrue(resolver.currentWeightBytes() <= resolver.maxWeightBytes());
        initial.clearCaches();
        assertEquals(0, resolver.currentWeightBytes());
        TerrainServices.syncEarthSettings(
                EarthGenConfig.DEFAULT_ZOOM + 1,
                EarthGenConfig.DEFAULT_MAX_MOUNTAIN_Y,
                EarthGenConfig.DEFAULT_OCEAN_FLOOR_Y);
        assertNotSame(
                resolver,
                TerrainServices.requireContext().terrainRuntimeState().inlandLakeResolver());
    }

    @Test
    void recoveryTileServiceIsLazyByZoomThreshold() {
        TerrainServices.bootstrap(tempDir);
        EarthRuntimeContext initial = TerrainServices.requireContext();
        assertNull(initial.services().recoveryTileService());

        TerrainServices.syncEarthSettings(
                11, EarthGenConfig.DEFAULT_MAX_MOUNTAIN_Y, EarthGenConfig.DEFAULT_OCEAN_FLOOR_Y);
        EarthRuntimeContext upgraded = TerrainServices.requireContext();
        assertNotNull(upgraded.services().recoveryTileService());
    }

    @Test
    void oceanRecoveryProvisionsZoomTenAndZoomEightSourcesAtHighZoom() {
        TerrainServices.bootstrap(tempDir);
        TerrainServices.syncEarthSettings(
                12, EarthGenConfig.DEFAULT_MAX_MOUNTAIN_Y, EarthGenConfig.DEFAULT_OCEAN_FLOOR_Y);

        EarthRuntimeContext context = TerrainServices.requireContext();

        assertNotNull(
                context.services().terrainSourceTileService(OceanBathymetryRecovery.SOURCE_ZOOM));
        assertNotNull(
                context.services()
                        .terrainSourceTileService(OceanBathymetryRecovery.FALLBACK_SOURCE_ZOOM));
    }

    @Test
    void badTileSupplementalSourceServiceIsProvisionedWhenNeeded() {
        TerrainServices.bootstrap(tempDir);
        TerrainServices.syncEarthSettings(
                9, EarthGenConfig.DEFAULT_MAX_MOUNTAIN_Y, EarthGenConfig.DEFAULT_OCEAN_FLOOR_Y);

        EarthRuntimeContext context = TerrainServices.requireContext();
        TerrariumTileService sourceZoomEight = context.services().terrainSourceTileService(8);

        assertNotNull(sourceZoomEight);
        assertEquals(8, sourceZoomEight.zoom());
        assertNull(context.services().recoveryTileService());
    }

    @Test
    void noUnneededSupplementalSourceServiceAtDefaultZoomEight() throws IOException {
        Files.createDirectories(tempDir.resolve("config"));
        Files.writeString(
                tempDir.resolve("config").resolve(TerrariumRuntimeConfig.FILE_NAME),
                "tiles.coastline.base_url=\n");
        TerrainServices.bootstrap(tempDir);

        EarthRuntimeContext context = TerrainServices.requireContext();

        assertNull(context.services().terrainSourceTileService(10));
        assertNull(context.services().terrainSourceTileService(6));
        assertNull(context.services().coastline());
        assertNotNull(context.services().terrainSourceTileService(7));
        assertEquals(7, context.services().terrainSourceTileService(7).zoom());
    }

    @Test
    void coastlineLandRecoverySourcesShareTheBudgetAndPerformNoStartupDownloads()
            throws IOException {
        TerrainServices.bootstrap(tempDir);
        EarthRuntimeServices services = TerrainServices.requireContext().services();
        long recoveryBytes = TerrainServices.runtimeConfig().tileBudgetBytes() / 9L * 2L;
        long allocated = services.coastline().maxWeightBytes();
        for (int zoom = 6; zoom <= EarthGenConfig.MAX_ZOOM; zoom++) {
            if (zoom == 8) {
                continue;
            }
            TerrariumTileService source = services.terrainSourceTileService(zoom);
            assertNotNull(source);
            allocated += source.configuredMemoryCacheMaxWeightBytes();
            assertEquals(0, source.currentMemoryCacheWeightBytes());
        }
        assertEquals(recoveryBytes, allocated);
        assertNull(
                services.recoveryTileService(),
                "Provisioning finer land data must not enable automatic ocean recovery");
        try (var files = Files.walk(tempDir)) {
            assertTrue(files.noneMatch(path -> path.getFileName().toString().endsWith(".png")));
        }
    }

    @Test
    void zoomSwitchRebuildsRuntimeServices() {
        TerrainServices.bootstrap(tempDir);
        EarthRuntimeContext initial = TerrainServices.requireContext();

        TerrainServices.syncEarthSettings(
                EarthGenConfig.DEFAULT_ZOOM + 1,
                EarthGenConfig.DEFAULT_MAX_MOUNTAIN_Y,
                EarthGenConfig.DEFAULT_OCEAN_FLOOR_Y);

        EarthRuntimeContext switched = TerrainServices.requireContext();
        assertNotSame(initial, switched);
        assertNotSame(initial.services().tileService(), switched.services().tileService());
        assertNotSame(
                initial.services().surfaceWaterTileService(),
                switched.services().surfaceWaterTileService());
        assertNotSame(
                initial.services().ecoregionTileService(),
                switched.services().ecoregionTileService());
    }

    @Test
    void profileOnlySwitchReusesServiceInstances() {
        TerrainServices.bootstrap(tempDir);
        EarthRuntimeContext initial = TerrainServices.requireContext();

        TerrainServices.syncEarthSettings(
                EarthGenConfig.DEFAULT_ZOOM,
                EarthGenConfig.DEFAULT_MAX_MOUNTAIN_Y - 5,
                EarthGenConfig.DEFAULT_OCEAN_FLOOR_Y + 5);

        EarthRuntimeContext switched = TerrainServices.requireContext();
        assertNotSame(initial, switched);
        assertNotSame(initial.terrainRuntimeState(), switched.terrainRuntimeState());
        assertSame(initial.services().tileService(), switched.services().tileService());
        assertSame(
                initial.services().ecoregionTileService(),
                switched.services().ecoregionTileService());
        assertSame(
                initial.services().surfaceWaterTileService(),
                switched.services().surfaceWaterTileService());
    }

    @Test
    void seaLevelOnlySwitchReusesServiceInstances() {
        TerrainServices.bootstrap(tempDir);
        EarthRuntimeContext initial = TerrainServices.requireContext();

        TerrainServices.syncEarthSettings(
                EarthGenConfig.DEFAULT_ZOOM,
                EarthGenConfig.DEFAULT_MAX_MOUNTAIN_Y,
                EarthGenConfig.DEFAULT_OCEAN_FLOOR_Y,
                EarthGenConfig.DEFAULT_SEA_LEVEL + 5);

        EarthRuntimeContext switched = TerrainServices.requireContext();
        assertNotSame(initial, switched);
        assertEquals(EarthGenConfig.DEFAULT_SEA_LEVEL + 5, switched.profile().seaLevel());
        assertNotSame(initial.terrainRuntimeState(), switched.terrainRuntimeState());
        assertSame(initial.services().tileService(), switched.services().tileService());
        assertSame(
                initial.services().ecoregionTileService(),
                switched.services().ecoregionTileService());
        assertSame(
                initial.services().surfaceWaterTileService(),
                switched.services().surfaceWaterTileService());
    }

    @Test
    void heightModeOnlySwitchReusesServiceInstances() {
        TerrainServices.bootstrap(tempDir);
        EarthRuntimeContext initial = TerrainServices.requireContext();

        TerrainServices.syncEarthSettings(
                EarthGenConfig.DEFAULT_ZOOM,
                EarthGenConfig.DEFAULT_MAX_MOUNTAIN_Y,
                EarthGenConfig.DEFAULT_OCEAN_FLOOR_Y,
                EarthGenConfig.DEFAULT_SEA_LEVEL,
                TerrainHeightMode.SEA_LEVEL_DETAIL,
                TerrainHeightMode.HIGH_ELEVATION_DETAIL);

        EarthRuntimeContext switched = TerrainServices.requireContext();
        assertNotSame(initial, switched);
        assertEquals(TerrainHeightMode.SEA_LEVEL_DETAIL, switched.profile().belowSeaHeightMode());
        assertEquals(
                TerrainHeightMode.HIGH_ELEVATION_DETAIL, switched.profile().aboveSeaHeightMode());
        assertNotSame(initial.terrainRuntimeState(), switched.terrainRuntimeState());
        assertSame(initial.services().tileService(), switched.services().tileService());
        assertSame(
                initial.services().ecoregionTileService(),
                switched.services().ecoregionTileService());
        assertSame(
                initial.services().surfaceWaterTileService(),
                switched.services().surfaceWaterTileService());
    }

    @Test
    void staticAdaptersDelegateToContextServices() {
        TerrainServices.bootstrap(tempDir);
        EarthRuntimeContext context = TerrainServices.requireContext();
        assertNotNull(context.services());
        assertSame(context.services().tileService(), TerrainServices.tileService());
        if (context.services().recoveryTileService() != null) {
            assertSame(
                    context.services().recoveryTileService(),
                    TerrainServices.recoveryTileService());
        } else {
            assertNull(context.services().recoveryTileService());
        }
        assertSame(
                context.services().ecoregionTileService(), TerrainServices.ecoregionTileService());
        assertSame(
                context.services().surfaceWaterTileService(),
                TerrainServices.surfaceWaterTileService());
    }

    @Test
    void clearingCachesKeepsSameRuntimeContextInstance() {
        TerrainServices.bootstrap(tempDir);
        EarthRuntimeContext initial = TerrainServices.requireContext();

        TerrainServices.clearRuntimeCaches();

        EarthRuntimeContext afterClear = TerrainServices.requireContext();
        assertSame(initial, afterClear);
    }

    @Test
    void refreshRuntimeContextForTestingRebuildsWithRequestedProfile() {
        TerrainServices.bootstrap(tempDir);
        EarthRuntimeContext initial = TerrainServices.requireContext();

        EarthRuntimeContext refreshed =
                TerrainServices.refreshRuntimeContextForTesting(
                        new EarthGenerationProfile(
                                EarthGenConfig.DEFAULT_ZOOM,
                                EarthGenConfig.DEFAULT_MAX_MOUNTAIN_Y - 4,
                                EarthGenConfig.DEFAULT_OCEAN_FLOOR_Y + 4));

        assertNotSame(initial, refreshed);
        assertSame(refreshed, TerrainServices.requireContext());
    }

    @Test
    void syncEarthSettingsPreservesNonShapePresetFields() {
        TerrainServices.bootstrap(tempDir);
        EarthGenerationProfile customProfile =
                new EarthGenerationProfile(
                        EarthGenConfig.DEFAULT_ZOOM,
                        EarthGenConfig.DEFAULT_MAX_MOUNTAIN_Y,
                        EarthGenConfig.DEFAULT_OCEAN_FLOOR_Y,
                        EarthGenConfig.DEFAULT_SEA_LEVEL + 7,
                        "https://example.com/terrarium",
                        "https://example.com/biomes",
                        "https://example.com/water",
                        "none",
                        new EarthWorldgenToggles(false, false, false, false, false, false),
                        false,
                        10.5,
                        20.5);
        TerrainServices.syncEarthProfile(customProfile);

        TerrainServices.syncEarthSettings(
                EarthGenConfig.DEFAULT_ZOOM + 1,
                EarthGenConfig.DEFAULT_MAX_MOUNTAIN_Y,
                EarthGenConfig.DEFAULT_OCEAN_FLOOR_Y);

        EarthGenerationProfile afterZoomChange = TerrainServices.requireContext().profile();
        assertEquals("https://example.com/terrarium", afterZoomChange.terrainBaseUrl());
        assertEquals("https://example.com/biomes", afterZoomChange.biomesBaseUrl());
        assertEquals("https://example.com/water", afterZoomChange.surfaceWaterBaseUrl());
        assertEquals("none", afterZoomChange.terrainFixes());
        assertEquals(false, afterZoomChange.worldgenToggles().villages());
        assertEquals(false, afterZoomChange.worldBorder());
        assertEquals(10.5, afterZoomChange.spawnLatitude());
        assertEquals(20.5, afterZoomChange.spawnLongitude());
        assertEquals(EarthGenConfig.DEFAULT_SEA_LEVEL + 7, afterZoomChange.seaLevel());
    }

    @Test
    void bootstrapAppliesRuntimeConfigToServicesAndTerrainState() throws IOException {
        Path configDir = tempDir.resolve("config");
        Files.createDirectories(configDir);
        Files.writeString(
                configDir.resolve(TerrariumRuntimeConfig.FILE_NAME),
                "memory.total_budget_mb=160\n"
                        + "memory.tiles_budget_percent=80\n"
                        + "memory.tile_ttl_seconds=31\n"
                        + "memory.snapshot_ttl_seconds=90\n"
                        + "memory.local_chunk_entries=18\n"
                        + "memory.local_biome_entries=5\n"
                        + "memory.local_idle_seconds=7\n"
                        + "io.shared_tile_threads=5\n"
                        + "tiles.terrain.prefetch_radius=1\n"
                        + "tiles.recovery.prefetch_radius=2\n"
                        + "tiles.surface_water.prefetch_radius=3\n"
                        + "tiles.ecoregion.prefetch_radius=0\n"
                        + "tiles.coastline.base_url=https://example.com/coastline/\n"
                        + "inland_water.enabled=false\n"
                        + "inland_water.min_water_months=4\n");

        TerrainServices.bootstrap(tempDir);
        TerrainServices.syncEarthSettings(
                11, EarthGenConfig.DEFAULT_MAX_MOUNTAIN_Y, EarthGenConfig.DEFAULT_OCEAN_FLOOR_Y);
        EarthRuntimeContext context = TerrainServices.requireContext();
        TerrariumRuntimeConfig config = TerrainServices.runtimeConfig();
        long totalTileBytes = config.tileBudgetBytes();
        long unit = totalTileBytes / 9L;
        long terrainBudget = unit * 3L + (totalTileBytes - unit * 9L);
        long recoveryBudget = unit * 2L;
        long surfaceBudget = unit * 3L;
        long ecoregionBudget = unit;

        assertEquals(
                config.snapshotBudgetBytes(),
                context.terrainRuntimeState().snapshotCacheMaxWeightBytes()
                        + context.terrainRuntimeState().inlandLakeResolver().maxWeightBytes());
        assertEquals(90, context.terrainRuntimeState().snapshotCacheTtlSeconds());
        assertEquals(18, context.terrainRuntimeState().chunkLocalCacheEntries());
        assertEquals(5, context.terrainRuntimeState().biomeLocalCacheEntries());
        assertEquals(7, context.terrainRuntimeState().threadLocalIdleSeconds());
        // Fresh profiles use explicit world defaults; properties are only a decoder migration
        // fallback.
        assertEquals(
                InlandWaterSettings.DEFAULT, context.terrainRuntimeState().inlandWaterSettings());

        assertEquals(
                terrainBudget,
                context.services().tileService().configuredMemoryCacheMaxWeightBytes());
        assertEquals(31, context.services().tileService().configuredMemoryCacheTtlSeconds());
        assertEquals(1, context.services().tileService().configuredPrefetchRadius());
        assertEquals(5, context.services().tileService().configuredIoThreads());

        TerrariumTileService sourceZoomTen = context.services().recoveryTileService();
        TerrariumTileService sourceZoomEight = context.services().terrainSourceTileService(8);
        TerrariumTileService sourceZoomSeven = context.services().terrainSourceTileService(7);
        TerrariumTileService sourceZoomSix = context.services().terrainSourceTileService(6);
        assertEquals("https://example.com/coastline", config.coastlineBaseUrl(context.profile()));
        assertEquals(0, context.services().coastline().weightBytes());
        assertNotNull(sourceZoomTen);
        assertNotNull(sourceZoomEight);
        assertNotNull(sourceZoomSeven);
        assertEquals(
                recoveryBudget,
                sourceZoomTen.configuredMemoryCacheMaxWeightBytes()
                        + sourceZoomEight.configuredMemoryCacheMaxWeightBytes()
                        + sourceZoomSeven.configuredMemoryCacheMaxWeightBytes()
                        + sourceZoomSix.configuredMemoryCacheMaxWeightBytes()
                        + context.services()
                                .terrainSourceTileService(12)
                                .configuredMemoryCacheMaxWeightBytes()
                        + context.services().coastline().maxWeightBytes());
        assertEquals(31, sourceZoomTen.configuredMemoryCacheTtlSeconds());
        assertEquals(2, sourceZoomTen.configuredPrefetchRadius());
        assertEquals(5, sourceZoomTen.configuredIoThreads());
        assertEquals(31, sourceZoomEight.configuredMemoryCacheTtlSeconds());
        assertEquals(2, sourceZoomEight.configuredPrefetchRadius());
        assertEquals(5, sourceZoomEight.configuredIoThreads());

        assertEquals(
                surfaceBudget,
                context.services().surfaceWaterTileService().configuredMemoryCacheMaxWeightBytes());
        assertEquals(
                31, context.services().surfaceWaterTileService().configuredMemoryCacheTtlSeconds());
        assertEquals(3, context.services().surfaceWaterTileService().configuredPrefetchRadius());
        assertEquals(5, context.services().surfaceWaterTileService().configuredIoThreads());

        assertEquals(
                ecoregionBudget,
                context.services().ecoregionTileService().configuredMemoryCacheMaxWeightBytes());
        assertEquals(
                31, context.services().ecoregionTileService().configuredMemoryCacheTtlSeconds());
        assertEquals(0, context.services().ecoregionTileService().configuredPrefetchRadius());
        assertEquals(5, context.services().ecoregionTileService().configuredIoThreads());
    }
}
