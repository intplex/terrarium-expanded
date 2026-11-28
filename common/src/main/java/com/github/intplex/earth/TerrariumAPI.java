package com.github.intplex.earth;

import com.github.intplex.earth.biome.EcoregionBiomeSource;
import java.util.Objects;
import java.util.Optional;
import net.minecraft.world.level.chunk.ChunkGenerator;

/** Supported integration entry point, shared by the Fabric and NeoForge builds. */
public final class TerrariumAPI {
    private TerrariumAPI() {
    }

    /**
     * Captures the supplied generator's Earth configuration without loading tiles
     * or initializing services. Wrappers exposing the Earth biome source work
     * directly; otherwise the caller must supply its underlying Earth generator.
     */
    public static Optional<EarthContext> findEarthContext(ChunkGenerator generator) {
        Objects.requireNonNull(generator, "generator");
        if (!(generator.getBiomeSource() instanceof EcoregionBiomeSource source)) {
            return Optional.empty();
        }
        return Optional.of(new EarthContext(source.zoom(), source.biomesBaseUrl(), source.baseBiomeMappings()));
    }

    /**
     * Expected failure to obtain external data, including an unavailable compatible
     * runtime or a service closing during a request. This is not a no-data sample.
     */
    public static final class DataUnavailableException extends IllegalStateException {
        private static final long serialVersionUID = 1L;

        public DataUnavailableException(String message, Throwable cause) {
            super(message, cause);
        }
    }
}
