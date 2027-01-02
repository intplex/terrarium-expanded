package com.github.intplex.earth.biome;

import com.github.intplex.earth.terrain.EarthGenerationProfile;

import net.minecraft.core.Holder;
import net.minecraft.world.level.biome.Biome;

import java.util.LinkedHashSet;
import java.util.Map;
import java.util.Set;

/** Test-only access to package-private sampler types; production internals remain private. */
public final class EcoregionApiTestSources {
    private EcoregionApiTestSources() {}

    public static EcoregionBiomeSource create(
            EarthGenerationProfile profile, Map<Integer, Holder<Biome>> biomes) {
        Holder<Biome> fallback = dummyBiome();
        Set<Holder<Biome>> possible = new LinkedHashSet<>(biomes.values());
        possible.add(fallback);
        var mapping =
                new EcoregionBiomeMappings.ResolvedBiomeMapping(
                        Map.copyOf(biomes),
                        fallback,
                        fallback,
                        fallback,
                        fallback,
                        fallback,
                        fallback,
                        fallback,
                        fallback,
                        fallback,
                        fallback,
                        fallback,
                        Set.copyOf(possible));
        return new EcoregionBiomeSource(
                mapping,
                new EcoregionBiomeSource.SamplingAdapters(
                        (x, z) -> {
                            throw new AssertionError("API must use its bound ecoregion service");
                        },
                        (x, z, rgb) -> {
                            throw new AssertionError("API must not sample terrain");
                        },
                        (x, z) -> {
                            throw new AssertionError("API must not sample inland water");
                        },
                        (biome, x, y, z, position) -> {
                            throw new AssertionError("API must not sample snow or temperature");
                        }),
                profile);
    }

    @SuppressWarnings({"rawtypes", "unchecked"})
    private static Holder<Biome> dummyBiome() {
        return (Holder<Biome>) (Holder) Holder.direct(new Object());
    }
}
