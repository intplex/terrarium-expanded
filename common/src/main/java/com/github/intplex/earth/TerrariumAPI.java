package com.github.intplex.earth;

import com.github.intplex.earth.biome.EcoregionBiomeSource;

import net.minecraft.world.level.biome.BiomeSource;
import net.minecraft.world.level.chunk.ChunkGenerator;

import java.util.Objects;
import java.util.Optional;

/** Supported integration entry point, shared by the Fabric and NeoForge builds. */
public final class TerrariumAPI {
    private TerrariumAPI() {}

    /**
     * Captures the supplied generator's Earth configuration without loading tiles or initializing
     * services. Wrappers exposing the Earth biome source work directly; otherwise supply the
     * underlying Earth generator or pass its biome source to {@link
     * #findEarthContextFromBiomeSource(BiomeSource)}.
     */
    public static Optional<EarthContext> findEarthContext(ChunkGenerator generator) {
        Objects.requireNonNull(generator, "generator");
        return findEarthContextFromBiomeSource(generator.getBiomeSource());
    }

    /**
     * Captures the supplied Earth biome source's configuration without loading tiles or
     * initializing services. For wrappers, supply the underlying source. Returns empty for a
     * non-Earth source; null throws {@link NullPointerException}.
     */
    public static Optional<EarthContext> findEarthContextFromBiomeSource(BiomeSource biomeSource) {
        Objects.requireNonNull(biomeSource, "biomeSource");
        if (!(biomeSource instanceof EcoregionBiomeSource source)) {
            return Optional.empty();
        }
        return Optional.of(
                new EarthContext(
                        source.zoom(), source.biomesBaseUrl(), source.baseBiomeMappings()));
    }

    /**
     * Expected failure to obtain external data, including an unavailable compatible runtime or a
     * service closing during a request. This is not a no-data sample.
     */
    public static final class DataUnavailableException extends IllegalStateException {
        private static final long serialVersionUID = 1L;

        public DataUnavailableException(String message, Throwable cause) {
            super(message, cause);
        }
    }
}
