package com.github.intplex.earth.biome;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.github.intplex.earth.EarthGenConfig;
import com.github.intplex.earth.terrain.EarthGenerationProfile;
import com.github.intplex.earth.terrain.OceanSurfaceTemperatureService;
import com.github.intplex.earth.terrain.TerrainServices;
import com.github.intplex.earth.terrain.WaterBodyKind;
import com.github.intplex.visualtest.PreviewBiomes;

import net.minecraft.SharedConstants;
import net.minecraft.core.Holder;
import net.minecraft.core.HolderLookup;
import net.minecraft.core.registries.Registries;
import net.minecraft.data.registries.VanillaRegistries;
import net.minecraft.server.Bootstrap;
import net.minecraft.world.level.biome.Biome;
import net.minecraft.world.level.biome.Biomes;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.atomic.AtomicInteger;

/** Controlled production-source inputs using real vanilla biome values and registry references. */
class PreviewBiomesTest {
    private static HolderLookup.RegistryLookup<Biome> registry;
    private static EcoregionBiomeMappings.ResolvedBiomeMapping resolved;
    private static final EarthGenerationProfile PROFILE =
            new EarthGenerationProfile(
                    EarthGenConfig.DEFAULT_ZOOM,
                    EarthGenConfig.DEFAULT_MAX_MOUNTAIN_Y,
                    EarthGenConfig.DEFAULT_OCEAN_FLOOR_Y);

    @BeforeAll
    static void bootstrap() {
        SharedConstants.tryDetectVersion();
        Bootstrap.bootStrap();
        registry = VanillaRegistries.createLookup().lookupOrThrow(Registries.BIOME);
        resolved =
                EcoregionBiomeMappings.resolveForBiomeLookup(
                        registry, BiomeIntegrationMode.VANILLA);
    }

    @AfterEach
    void cleanUp() {
        OceanSurfaceTemperatureService.setPackedSstForTesting(null);
        TerrainServices.shutdown();
        EarthGenConfig.setActiveMaxTerrainY(EarthGenConfig.DEFAULT_MAX_MOUNTAIN_Y);
        EarthGenConfig.resetActiveTerrainProfile();
        EarthGenConfig.setActiveZoom(EarthGenConfig.DEFAULT_ZOOM);
    }

    @Test
    void negativeQuartBoundariesAndRepeatedCellsAcrossASeamMatchDirectSource() {
        List<Integer> sampledX = new ArrayList<>();
        EcoregionBiomeSource source =
                source(
                        Map.of(0x112233, registry.getOrThrow(Biomes.PLAINS)),
                        (x, z) -> {
                            sampledX.add(x);
                            return color(0x112233);
                        },
                        70,
                        WaterBodyKind.NONE);
        PreviewBiomes preview = new PreviewBiomes(source, registry);
        int[] blocks = {-5, -4, -1, 0, 3, 4};
        for (int block : blocks) {
            String observed = preview.idAt(block, -1);
            assertEquals(id(source.getNoiseBiome(Math.floorDiv(block, 4), 0, -1, null)), observed);
            assertEquals("minecraft:plains", observed);
        }
        assertEquals(List.of(-8, -4, 0, 4), sampledX);
        assertEquals(4, preview.quartCellsSampled());
        // A neighbouring tile retains its own samples but shares this source/cache boundary.
        for (int block : new int[] {-1, 0, 3, 4, -5}) {
            preview.idAt(block, -1);
        }
        assertEquals(4, preview.quartCellsSampled());
        assertEquals(List.of(-8, -4, 0, 4), sampledX);
    }

    @Test
    void cacheRetainsCellsAfterTheProductionTwoEntryHotCacheEvictsThem() {
        AtomicInteger calls = new AtomicInteger();
        EcoregionBiomeSource source =
                source(
                        Map.of(0x112233, registry.getOrThrow(Biomes.PLAINS)),
                        (x, z) -> {
                            calls.incrementAndGet();
                            return color(0x112233);
                        },
                        70,
                        WaterBodyKind.NONE);
        PreviewBiomes preview = new PreviewBiomes(source, registry);
        for (int x : new int[] {-5, -1, 0, 4, 8, -5, -1, 0}) {
            preview.idAt(x, 0);
        }
        assertEquals(5, calls.get());
        assertEquals(5, preview.quartCellsSampled());
    }

    @ParameterizedTest
    @CsvSource({"false,minecraft:river", "true,minecraft:frozen_river"})
    void frozenAndOrdinaryRiversUseActualBiomeTemperature(boolean frozen, String expected) {
        Holder<Biome> base = registry.getOrThrow(frozen ? Biomes.SNOWY_PLAINS : Biomes.PLAINS);
        EcoregionBiomeSource source =
                source(Map.of(0x112233, base), (x, z) -> color(0x112233), 70, WaterBodyKind.RIVER);
        PreviewBiomes preview = new PreviewBiomes(source, registry);
        assertEquals(expected, preview.idAt(-1, 3));
        assertEquals(id(source.getNoiseBiome(-1, 0, 0, null)), preview.idAt(-1, 3));
        assertEquals(
                id(source.getNoiseBiome(-1, -1000, 0, null)),
                preview.idAt(-1, 3),
                "The no-delegate source is height independent");
    }

    @Test
    void disabledInlandWaterRetainsBaseBiomeWithNoColdTest() {
        Holder<Biome> base = registry.getOrThrow(Biomes.SNOWY_PLAINS);
        AtomicInteger snowCalls = new AtomicInteger();
        EcoregionBiomeSource source =
                new EcoregionBiomeSource(
                        mapping(Map.of(0x112233, base)),
                        new EcoregionBiomeSource.SamplingAdapters(
                                (x, z) -> color(0x112233),
                                (x, z, hint) -> 70,
                                (x, z) ->
                                        new EcoregionBiomeSource.InlandWaterSample(
                                                WaterBodyKind.NONE, Integer.MIN_VALUE),
                                (biome, x, y, z, pos) -> {
                                    snowCalls.incrementAndGet();
                                    return true;
                                }),
                        PROFILE,
                        BiomeIntegrationMode.VANILLA);
        PreviewBiomes preview = new PreviewBiomes(source, registry);
        assertEquals("minecraft:snowy_plains", preview.idAt(0, 0));
        assertEquals(0, snowCalls.get());
    }

    @ParameterizedTest
    @CsvSource({
        "-1,minecraft:frozen_ocean,minecraft:deep_frozen_ocean",
        "2,minecraft:cold_ocean,minecraft:deep_cold_ocean",
        "10,minecraft:ocean,minecraft:deep_ocean",
        "18,minecraft:lukewarm_ocean,minecraft:deep_lukewarm_ocean",
        "26,minecraft:warm_ocean,minecraft:deep_lukewarm_ocean"
    })
    void unmappedColorsUseProductionOceanDepthAndTemperatureBands(
            int degrees, String shallow, String deep) {
        short[] temperature = new short[180 * 360];
        Arrays.fill(temperature, (short) (degrees * 100));
        OceanSurfaceTemperatureService.setPackedSstForTesting(temperature);
        for (boolean deepWater : new boolean[] {false, true}) {
            int terrainY = EarthGenConfig.mapMetersToTerrainY(deepWater ? -2000 : -20);
            EcoregionBiomeSource source =
                    source(Map.of(), (x, z) -> color(0x123456), terrainY, WaterBodyKind.NONE);
            PreviewBiomes preview = new PreviewBiomes(source, registry);
            assertEquals(deepWater ? deep : shallow, preview.idAt(0, 0));
            assertEquals(id(source.getNoiseBiome(0, 0, 0, null)), preview.idAt(0, 0));
        }
    }

    @Test
    void sourceFailuresNameRequestedAndProductionCoordinatesAndDoNotCacheFailure() {
        AtomicInteger attempts = new AtomicInteger();
        EcoregionBiomeSource source =
                source(
                        Map.of(0x112233, registry.getOrThrow(Biomes.PLAINS)),
                        (x, z) -> {
                            if (attempts.getAndIncrement() == 0) {
                                throw new IllegalStateException(
                                        "Missing temperature bytes fixture");
                            }
                            return color(0x112233);
                        },
                        70,
                        WaterBodyKind.NONE);
        PreviewBiomes preview = new PreviewBiomes(source, registry);
        var failure = assertThrows(IllegalStateException.class, () -> preview.idAt(-5, 3));
        assertTrue(
                failure.getMessage()
                        .contains(
                                "blockX=-5 blockZ=3 quartX=-2 quartZ=0 sourceBlockX=-8 sourceBlockZ=0"));
        assertTrue(failure.getCause().getMessage().contains("Missing temperature"));
        assertEquals(0, preview.quartCellsSampled());
        assertEquals("minecraft:plains", preview.idAt(-5, 3));
    }

    @Test
    void directUnregisteredHoldersCannotBecomeAnInventedRegistryId() {
        Holder<Biome> direct = Holder.direct(registry.getOrThrow(Biomes.PLAINS).value());
        EcoregionBiomeSource source =
                source(Map.of(0x112233, direct), (x, z) -> color(0x112233), 70, WaterBodyKind.NONE);
        PreviewBiomes preview = new PreviewBiomes(source, registry);
        var failure = assertThrows(IllegalStateException.class, () -> preview.idAt(4, -1));
        assertTrue(failure.getCause().getMessage().contains("unregistered biome holder"));
        assertEquals(0, preview.quartCellsSampled());
    }

    private static EcoregionBiomeSource source(
            Map<Integer, Holder<Biome>> colors,
            EcoregionBiomeSource.ColorSampler colorSampler,
            int terrainY,
            WaterBodyKind water) {
        return new EcoregionBiomeSource(
                mapping(colors),
                new EcoregionBiomeSource.SamplingAdapters(
                        colorSampler,
                        (x, z, hint) -> terrainY,
                        (x, z) -> new EcoregionBiomeSource.InlandWaterSample(water, 63),
                        EcoregionBiomeSource.SamplingAdapters.defaults().biomeColdSampler()),
                PROFILE,
                BiomeIntegrationMode.VANILLA);
    }

    private static EcoregionBiomeSource.ColorSample color(int rgb) {
        return new EcoregionBiomeSource.ColorSample(
                rgb, EcoregionBiomeSource.FallbackReason.UNMAPPED_COLOR, null, 0, 0);
    }

    private static String id(Holder<Biome> holder) {
        return holder.unwrapKey().orElseThrow().identifier().toString();
    }

    private static EcoregionBiomeMappings.ResolvedBiomeMapping mapping(
            Map<Integer, Holder<Biome>> colors) {
        Set<Holder<Biome>> possible = new LinkedHashSet<>(resolved.possibleBiomes());
        possible.addAll(colors.values());
        return new EcoregionBiomeMappings.ResolvedBiomeMapping(
                colors,
                resolved.oceanBiome(),
                resolved.coldOceanBiome(),
                resolved.lukewarmOceanBiome(),
                resolved.warmOceanBiome(),
                resolved.frozenOceanBiome(),
                resolved.deepOceanBiome(),
                resolved.deepColdOceanBiome(),
                resolved.deepLukewarmOceanBiome(),
                resolved.deepFrozenOceanBiome(),
                resolved.riverBiome(),
                resolved.frozenRiverBiome(),
                possible);
    }
}
